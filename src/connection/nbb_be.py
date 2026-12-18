"""National Bank of Belgium SDMX dataflows and single-series downloads."""

import csv
import io
import re

import requests

from .insee_fr import period_date

from config.url_path import NBB_API_URL as BASE

STRUCTURE = 'application/vnd.sdmx.structure+json;version=1.0'
CSV = 'application/vnd.sdmx.data+csv;version=1.0.0'


def _segment(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*', value):
        raise ValueError(f'Invalid NBB identifier: {value!r}')
    return value


def _get(path, accept, params=None):
    response = requests.get(BASE + '/' + path, headers={'Accept': accept}, params=params, timeout=90)
    response.raise_for_status()
    return response


def search_dataflows(query):
    data = _get('dataflow/all/all/latest', STRUCTURE).json()['data']['dataflows']
    terms = query.casefold().split()
    return [{'id': f['id'], 'agency': f['agencyID'], 'version': f['version'],
             'title': f.get('name', f['id'])} for f in data
            if all(t in (f.get('name', '') + ' ' + f.get('description', '') + ' ' + f['id']).casefold() for t in terms)]


def get_dimensions(agency_id, flow_id, version):
    ref = '/'.join(_segment(v) for v in (agency_id, flow_id, version))
    data = _get('dataflow/' + ref, STRUCTURE, {'references': 'all'}).json()['data']
    structures = data.get('dataStructures', [])
    if len(structures) != 1:
        raise ValueError('NBB response must contain one data structure')
    dims = structures[0]['dataStructureComponents']['dimensionList'].get('dimensions', [])
    if not dims or any('id' not in d or 'position' not in d for d in dims):
        raise ValueError('NBB structure lacks ordered dimensions')
    dims = sorted(dims, key=lambda d: int(d['position']))
    return {'dimensions': dims, 'structure': data}


def get_codes(info, dimension):
    dim = next((d for d in info['dimensions'] if d['id'] == dimension), None)
    if dim is None:
        raise ValueError(f'Unknown NBB dimension: {dimension}')
    urn = dim.get('localRepresentation', {}).get('enumeration', '')
    match = re.search(r'Codelist=([^:]+):([^()]+)\(([^()]+)\)', urn)
    if not match:
        return []
    agency, code_id, version = match.groups()
    lists = [c for c in info['structure'].get('codelists', []) if c['id'] == code_id and c.get('agencyID') == agency and c.get('version') == version]
    return lists[0].get('codes', []) if len(lists) == 1 else []


def series_parameters(flow_ref, members):
    parts = flow_ref.split(',')
    if len(parts) != 3:
        raise ValueError('NBB flow reference must be agency,id,version')
    agency_id, flow_id, version = map(_segment, parts)
    if version.lower() == 'latest':
        raise ValueError('Use an exact NBB dataflow version')
    info = get_dimensions(agency_id, flow_id, version)
    dims = info['dimensions']
    if not isinstance(members, dict) or set(members) != {d['id'] for d in dims}:
        raise ValueError('Provide one code for every NBB non-time dimension')
    codes = [members[d['id']] for d in dims]
    if any(not isinstance(c, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', c) for c in codes):
        raise ValueError('Provide one valid NBB code for each dimension')
    for dim, code in zip(dims, codes, strict=True):
        available = get_codes(info, dim['id'])
        if available and code not in {item['id'] for item in available}:
            raise ValueError(f"Unknown NBB code {code!r} for {dim['id']}")
    flow = info['structure'].get('dataflows', [{}])[0]
    return ' · '.join([flow.get('name', flow_id), *codes]), {'agency_id': agency_id, 'flow_id': flow_id, 'version': version, 'key': '.'.join(codes)}


def single_series(agency_id, flow_id, version, key):
    info = get_dimensions(agency_id, flow_id, version)
    dims = info['dimensions']
    if not isinstance(key, str):
        raise ValueError('Invalid NBB series key')
    codes = key.split('.')
    if len(codes) != len(dims) or any(not re.fullmatch(r'[A-Za-z0-9_-]+', c) for c in codes):
        raise ValueError('NBB download requires one code per dimension')
    selected = dict(zip((d['id'] for d in dims), codes, strict=True))
    ref = ','.join(_segment(x) for x in (agency_id, flow_id, version))
    response = _get(f'data/{ref}/{key}', CSV, {'dimensionAtObservation': 'AllDimensions'})
    reader = csv.DictReader(io.StringIO(response.text.lstrip('\ufeff')))
    if not reader.fieldnames or not {'TIME_PERIOD', 'OBS_VALUE', *selected} <= set(reader.fieldnames):
        raise ValueError('Unexpected NBB CSV response')
    rows = list(reader)
    if not rows:
        raise ValueError('No observations for NBB selection')
    seen = set()
    for row in rows:
        if any(row.get(k) != v for k, v in selected.items()):
            raise ValueError('NBB response does not match selected dimensions')
        period = period_date(row['TIME_PERIOD'])
        if period in seen:
            raise ValueError(f'Duplicate NBB period: {period}')
        seen.add(period)
    return info, selected, rows
