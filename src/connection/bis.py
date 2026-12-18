"""BIS SDMX dataflow discovery and single-series downloads."""

import csv
import io
import re
from functools import lru_cache
from xml.etree import ElementTree as ET

import requests

from config.url_path import BIS_API_URL
from .sdmx import STRUCTURE, STRUCTURE_XML, flow_info, parse_structure, series_key
from .insee_fr import period_date


def _get(path, *, params=None, accept=STRUCTURE_XML):
    response = requests.get(f'{BIS_API_URL}/{path}', params=params,
                            headers={'Accept': accept}, timeout=90)
    response.raise_for_status()
    return response


def search_dataflows(query=''):
    root = ET.fromstring(_get('structure/dataflow/BIS').content)
    terms = query.casefold().split()
    flows = [flow_info(flow) for flow in root.iter(STRUCTURE + 'Dataflow')]
    return [flow for flow in flows if all(
        term in ' '.join((flow['id'], flow['title'], flow['description'] or '')).casefold()
        for term in terms
    )]


@lru_cache(maxsize=32)
def _versioned_structure(flow_id, version):
    return _get(f'structure/dataflow/BIS/{flow_id}/{version}',
                params={'references': 'descendants'}).content


def get_dimensions(flow_id, version=None):
    if not isinstance(flow_id, str) or not re.fullmatch(r'[A-Za-z0-9_@-]+', flow_id):
        raise ValueError('Invalid BIS dataflow ID')
    if version is None:
        matches = [flow for flow in search_dataflows(flow_id) if flow['id'] == flow_id]
        if len(matches) != 1:
            raise ValueError(f'BIS catalogue did not identify one dataflow: {flow_id}')
        version = matches[0]['version']
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', version):
        raise ValueError('Invalid BIS dataflow version')

    return parse_structure(_versioned_structure(flow_id, version), 'BIS', flow_id, version, source='BIS')


def series_parameters(flow_id, members):
    info = get_dimensions(flow_id)
    key = series_key(info, members, source='BIS')
    labels = [dim['codes'].get(members[dim['id']], members[dim['id']])
              for dim in info['dimensions']]
    return ' · '.join([info['title'], *labels]), {
        'flow_id': flow_id, 'version': info['version'], 'key': key,
    }


def single_series(flow_id, version, key, *, latest_only=False):
    info = get_dimensions(flow_id, version)
    parts = key.split('.') if isinstance(key, str) else []
    if len(parts) != len(info['dimensions']):
        raise ValueError('BIS download requires one code per dimension')
    selected = dict(zip((dim['id'] for dim in info['dimensions']), parts, strict=True))
    series_key(info, selected, source='BIS')
    params = {'format': 'csv'}
    if latest_only:
        params['lastNObservations'] = 1
    response = _get(f'data/dataflow/BIS/{flow_id}/{version}/{key}',
                    params=params, accept='text/csv')
    reader = csv.DictReader(io.StringIO(response.text.lstrip('\ufeff')))
    if not reader.fieldnames or not {'TIME_PERIOD', 'OBS_VALUE', *selected} <= set(reader.fieldnames):
        raise ValueError('Unexpected BIS CSV response')
    rows = []
    seen = set()
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError('Malformed BIS observation row')
        if any(row[dim] != code for dim, code in selected.items()):
            raise ValueError('BIS response does not match selected dimensions')
        period = period_date(row['TIME_PERIOD'])
        if period in seen:
            raise ValueError(f'Duplicate BIS period: {period}')
        seen.add(period)
        rows.append(row)
    if not rows:
        raise ValueError('No observations for BIS selection')
    return info, selected, rows


def observation_value(row):
    """Normalize BIS missing-value markers while retaining the observation date."""
    value = row['OBS_VALUE']
    return None if value.casefold() == 'nan' and row.get('OBS_STATUS') == 'M' else value


def metadata(flow_id, version, key):
    info, selected, rows = single_series(flow_id, version, key, latest_only=True)
    return describe_series(info, selected, rows)


def describe_series(info, selected, rows):
    """Resolve BIS metadata from observation rows already retrieved for a series."""
    flow_id, version = info['id'], info['version']
    key = series_key(info, selected, source='BIS')
    row = max(rows, key=lambda item: period_date(item['TIME_PERIOD']))
    labels = {dim['id']: dim['codes'].get(selected[dim['id']], selected[dim['id']])
              for dim in info['dimensions']}
    attributes = {name: {'code': row[name], 'label': codes.get(row[name], row[name])}
                  for name, codes in info['attributes'].items() if row.get(name)}
    unit_label = attributes.get('UNIT_MEASURE', {}).get('label', '')
    index_base = re.fullmatch(r'Index, (\d{4}) = 100', unit_label)
    fields = {
        'series_id': f'{flow_id}:{version}:{key}',
        'name_from_provider': row.get('TITLE_TS') or ' · '.join([info['title'], *labels.values()]),
        'geography': labels.get('REF_AREA'),
        'frequency': {'A': 'annual', 'Q': 'quarterly', 'M': 'monthly',
                      'W': 'weekly', 'D': 'daily', 'S': 'semiannual'}.get(selected.get('FREQ')),
        'evidence': {'dataflow': {k: v for k, v in info.items() if k not in ('dimensions', 'attributes')},
                     'dimensions': selected, 'labels': labels, 'attributes': attributes,
                     'observation': row, 'api_url': f'{BIS_API_URL}/data/dataflow/BIS/{flow_id}/{version}/{key}'},
    }
    if index_base:
        fields.update(unit='index', scalar_unit=1, measure_type='index',
                      reference_period=index_base[1], stock_flow='not_applicable',
                      annualization='not_applicable')
    if flow_id == 'WS_EER':
        fields['evidence']['series_url'] = f'https://data.bis.org/topics/EER/BIS,{flow_id},{version}/{key}'
        fields['price_basis'] = {'R': 'real', 'N': 'nominal'}.get(selected.get('EER_TYPE'))
        if fields['price_basis'] == 'real':
            fields['concept'] = 'real effective exchange rate'
    return fields
