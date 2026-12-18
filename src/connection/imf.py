"""IMF Data Portal SDMX 2.1 discovery and exact series downloads."""

import re
from functools import lru_cache
from xml.etree import ElementTree as ET

import requests

from config.url_path import IMF_API_URL
from .sdmx import STRUCTURE, STRUCTURE_XML, flow_info, parse_structure, period_date, read_series_csv, series_key

DATA_CSV = 'application/vnd.sdmx.data+csv;version=1.0.0'


def _get(path, *, params=None, accept=STRUCTURE_XML):
    response = requests.get(f'{IMF_API_URL}/{path}', params=params,
                            headers={'Accept': accept}, timeout=90)
    response.raise_for_status()
    return response


def search_dataflows(query=''):
    root = ET.fromstring(_get('dataflow/all/all/latest').content)
    terms = query.casefold().split()
    matches = []
    for element in root.iter(STRUCTURE + 'Dataflow'):
        flow = flow_info(element)
        if all(term in ' '.join((flow['id'], flow['title'], flow['description'] or '')).casefold()
               for term in terms):
            matches.append({**flow, 'flow_ref': ','.join(flow[k] for k in ('agency', 'id', 'version'))})
    return matches


def _flow_parts(flow_ref):
    if not isinstance(flow_ref, str) or not re.fullmatch(
            r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*,[A-Za-z0-9_-]+(?:,[0-9]+(?:\.[0-9]+)*)?', flow_ref):
        raise ValueError('Provide an IMF flow reference as agency,flow[,version]')
    agency, flow, *version = flow_ref.split(',')
    return agency, flow, version[0] if version else None


@lru_cache(maxsize=16)
def _structure(agency, flow, version):
    return _get(f'dataflow/{agency}/{flow}/{version}', params={'references': 'descendants'}).content


def get_dimensions(flow_ref):
    agency, flow, version = _flow_parts(flow_ref)
    if version is None:
        payload = _get(f'dataflow/{agency}/{flow}/latest', params={'references': 'descendants'}).content
    else:
        payload = _structure(agency, flow, version)
    info = parse_structure(payload, agency, flow, version, source='IMF')
    return {**info, 'flow_ref': ','.join(info[field] for field in ('agency', 'id', 'version'))}


def _labels(info, selected):
    return {dim['id']: dim['codes'].get(selected[dim['id']], selected[dim['id']])
            for dim in info['dimensions']}


def series_parameters(flow_ref, members):
    info = get_dimensions(flow_ref)
    key = series_key(info, members, source='IMF')
    return ' · '.join([info['title'], *_labels(info, members).values()]), {
        'flow_ref': info['flow_ref'], 'key': key,
    }


def single_series(flow_ref, key, *, latest_only=False):
    if _flow_parts(flow_ref)[2] is None:
        raise ValueError('IMF downloads require an explicit dataflow version')
    info = get_dimensions(flow_ref)
    dimensions = [dim['id'] for dim in info['dimensions']]
    parts = key.split('.') if isinstance(key, str) else []
    if len(parts) != len(dimensions):
        raise ValueError('IMF downloads require one code per dimension')
    selected = dict(zip(dimensions, parts, strict=True))
    series_key(info, selected, source='IMF')
    params = {'lastNObservations': 1} if latest_only else None
    response = _get(f'data/{flow_ref}/{key}', params=params, accept=DATA_CSV)
    rows = read_series_csv(response.text, info, [key], source='IMF',
                           allow_dataset_attributes=True)[key]
    if not rows:
        raise ValueError('No observations for IMF selection')
    return info, selected, rows


def metadata(flow_ref, key):
    info, selected, rows = single_series(flow_ref, key, latest_only=True)
    return describe_series(info, selected, rows)


def describe_series(info, selected, rows):
    """Resolve IMF metadata from observation rows already retrieved for a series."""
    flow_ref = info['flow_ref']
    key = series_key(info, selected, source='IMF')
    row = max(rows, key=lambda item: period_date(item['TIME_PERIOD']))
    labels = _labels(info, selected)
    attributes = {name: {'code': row[name], 'label': codes.get(row[name], row[name])}
                  for name, codes in info['attributes'].items() if row.get(name)}
    evidence = {
        'dataflow': {k: v for k, v in info.items() if k not in ('dimensions', 'attributes')},
        'dimensions': selected, 'labels': labels, 'attributes': attributes, 'observation': row,
        'api_url': f'{IMF_API_URL}/data/{flow_ref}/{key}',
    }
    cutoff = row.get('LATEST_ACTUAL_ANNUAL_DATA', '')
    if re.fullmatch(r'0|[0-9]{4}', cutoff):
        evidence['latest_actual_year'] = int(cutoff)
    exponent = row.get('SCALE')
    scalar = 10 ** int(exponent) if exponent in ('0', '3', '4', '6', '9', '12') else None
    return {
        'series_id': f'{flow_ref}:{key}',
        'name_from_provider': ' · '.join([row.get('SERIES_NAME') or info['title'], *labels.values()]),
        'geography': labels.get('COUNTRY'),
        'frequency': {'A': 'annual', 'Q': 'quarterly', 'M': 'monthly', 'W': 'weekly',
                      'D': 'daily', 'S': 'semiannual'}.get(selected.get('FREQUENCY')),
        'unit': {'PT': 'percent', 'USD': 'USD'}.get(row.get('UNIT')),
        'scalar_unit': scalar,
        'evidence': evidence,
    }
