"""OECD Data Explorer discovery and versioned SDMX series downloads."""

import re
from functools import lru_cache
from xml.etree import ElementTree as ET

import requests

from config.url_path import OECD_API_HOST
from .sdmx import STRUCTURE, STRUCTURE_XML, flow_info, parse_structure, period_date, read_series_csv, series_key

PUBLIC = 'public'


def _base(space):
    if not isinstance(space, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', space):
        raise ValueError('Invalid OECD dissemination space')
    return f'{OECD_API_HOST}/{space}/rest'


def _get(path, *, space, params=None, accept=STRUCTURE_XML):
    response = requests.get(f'{_base(space)}/{path}', params=params,
                            headers={'Accept': accept}, timeout=90)
    response.raise_for_status()
    return response


def search_dataflows(query='', *, space=PUBLIC):
    response = _get('dataflow/all/all/latest', space=space, params={'detail': 'allstubs'})
    root = ET.fromstring(response.content)
    terms = query.casefold().split()
    matches = []
    for element in root.iter(STRUCTURE + 'Dataflow'):
        flow = flow_info(element)
        if all(term in ' '.join((flow['id'], flow['title'], flow['description'] or '')).casefold()
               for term in terms):
            matches.append({**flow, 'space': space,
                            'flow_ref': ','.join(flow[field] for field in ('agency', 'id', 'version'))})
    return matches


def _flow_parts(flow_ref):
    if not isinstance(flow_ref, str) or not re.fullmatch(
            r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*,[A-Za-z0-9_@-]+(?:,[0-9]+(?:\.[0-9]+)*)?', flow_ref):
        raise ValueError('Provide an OECD flow reference as agency,flow[,version]')
    agency, flow, *version = flow_ref.split(',')
    return agency, flow, version[0] if version else None


@lru_cache(maxsize=16)
def _structure(agency, flow, version, space):
    return _get(f'dataflow/{agency}/{flow}/{version}', space=space,
                params={'references': 'descendants'}).content


def get_dimensions(flow_ref, *, space=PUBLIC):
    agency, flow, version = _flow_parts(flow_ref)
    if version is None:
        payload = _get(f'dataflow/{agency}/{flow}/latest', space=space,
                       params={'references': 'descendants'}).content
    else:
        payload = _structure(agency, flow, version, space)
    info = parse_structure(payload, agency, flow, version, source='OECD')
    resolved = ','.join(info[field] for field in ('agency', 'id', 'version'))
    return {**info, 'space': space, 'flow_ref': resolved}


def _labels(info, selected):
    return {dim['id']: dim['codes'].get(selected[dim['id']], selected[dim['id']])
            for dim in info['dimensions']}


def series_parameters(flow_ref, members, *, space=PUBLIC):
    info = get_dimensions(flow_ref, space=space)
    key = series_key(info, members, source='OECD')
    return ' · '.join([info['title'], *_labels(info, members).values()]), {
        'flow_ref': info['flow_ref'], 'key': key, 'space': space,
    }


def fetch_series(flow_ref, keys, *, space=PUBLIC, latest_only=False):
    """Batch exact keys that vary in one dimension. Missing series have empty rows."""
    if _flow_parts(flow_ref)[2] is None:
        raise ValueError('OECD downloads require an explicit dataflow version')
    info = get_dimensions(flow_ref, space=space)
    dimensions = [dim['id'] for dim in info['dimensions']]
    selections = {}
    for key in keys:
        parts = key.split('.') if isinstance(key, str) else []
        if len(parts) != len(dimensions):
            raise ValueError('OECD downloads require one code per dimension')
        members = dict(zip(dimensions, parts, strict=True))
        series_key(info, members, source='OECD')
        selections[key] = members
    if not selections:
        raise ValueError('Provide at least one exact OECD key')
    columns = [sorted({members[dim] for members in selections.values()}) for dim in dimensions]
    if sum(len(codes) > 1 for codes in columns) > 1:
        raise ValueError('OECD batch keys may vary in only one dimension')
    query_key = '.'.join('+'.join(codes) for codes in columns)
    params = {'format': 'csvfile', 'dimensionAtObservation': 'AllDimensions'}
    if latest_only and space == PUBLIC:
        params['lastNObservations'] = 1
    response = _get(f'data/{flow_ref}/{query_key}', space=space, params=params, accept='text/csv')
    rows = read_series_csv(response.text, info, selections, source='OECD')
    return info, {key: (members, rows[key]) for key, members in selections.items()}


def single_series(flow_ref, key, *, space=PUBLIC, latest_only=False):
    info, series = fetch_series(flow_ref, [key], space=space, latest_only=latest_only)
    selected, rows = series[key]
    if not rows:
        raise ValueError('No observations for OECD selection')
    return info, selected, rows


def describe_series(info, selected, rows):
    """Read provider metadata from the same rows used for the download."""
    row = max(rows, key=lambda item: period_date(item['TIME_PERIOD']))
    labels = _labels(info, selected)
    attributes = {name: {'code': row[name], 'label': codes.get(row[name], row[name])}
                  for name, codes in info['attributes'].items() if row.get(name)}
    key = series_key(info, selected, source='OECD')
    space, flow_ref = info['space'], info['flow_ref']
    unit = labels.get('UNIT_MEASURE', '')
    fields = {
        'series_id': f'{space}:{flow_ref}:{key}',
        'identifier_to_api': {'agency': 'oecd', 'flow_ref': flow_ref, 'key': key, 'space': space},
        'name_from_provider': ' · '.join([info['title'], *labels.values()]),
        'geography': labels.get('REF_AREA'),
        'frequency': {'A': 'annual', 'Q': 'quarterly', 'M': 'monthly', 'W': 'weekly',
                      'D': 'daily', 'S': 'semiannual'}.get(selected.get('FREQ')),
        'seasonal_adjustment': {'Y': 'seasonally_adjusted', 'S': 'seasonally_adjusted',
                                'N': 'not_seasonally_adjusted'}.get(selected.get('ADJUSTMENT')),
        'unit': 'percent' if unit.casefold().startswith(('percent', 'per cent')) else None,
        'evidence': {'dataflow': {k: v for k, v in info.items() if k not in ('dimensions', 'attributes')},
                     'dimensions': selected, 'labels': labels, 'attributes': attributes,
                     'observation': row, 'api_url': f'{_base(space)}/data/{flow_ref}/{key}'},
    }
    multipliers = {item.get('UNIT_MULT') for item in rows}
    if len(multipliers) == 1:
        exponent = next(iter(multipliers))
        if exponent in ('0', '3', '4', '6', '9', '12'):
            fields['scalar_unit'] = 10 ** int(exponent)
    if selected.get('MEASURE') in ('UNE_LF_M', 'UNE_LF') and selected.get('UNIT_MEASURE') == 'PT_LF_SUB':
        fields.update(concept='unemployment rate', measure_type='rate',
                      price_basis='not_applicable', stock_flow='not_applicable',
                      annualization='not_applicable', reference_period='not_applicable')
    return fields


def metadata(flow_ref, key, *, space=PUBLIC):
    fields = describe_series(*single_series(flow_ref, key, space=space, latest_only=True))
    # The shared metadata entry point preserves the caller's query parameters.
    fields.pop('identifier_to_api')
    return fields
