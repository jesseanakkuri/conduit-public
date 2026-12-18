"""Stats NZ Aotearoa Data Explorer SDMX discovery and series."""

import csv
import io
import os
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import requests
from dotenv import load_dotenv

from .insee_fr import period_date

from config.url_path import STATS_NZ_API_URL as BASE

STRUCTURE = '{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure}'
COMMON = '{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common}'
CSV = 'application/vnd.sdmx.data+csv;version=1.0.0'


def _segment(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*', value):
        raise ValueError('Invalid Stats NZ identifier')
    return value


def _get(path, *, accept=None, params=None):
    load_dotenv(Path(__file__).resolve().parents[2] / '.env')
    key = os.getenv('STATS_NZ_API_KEY')
    if not key:
        raise RuntimeError('Set STATS_NZ_API_KEY in .env or the environment')
    headers = {'Ocp-Apim-Subscription-Key': key}
    if accept:
        headers['Accept'] = accept
    response = requests.get(f'{BASE}/{path}', headers=headers, params=params, timeout=60)
    response.raise_for_status()
    return response


def search_dataflows(query=''):
    root = ET.fromstring(_get('dataflow/STATSNZ/all/latest', accept='application/vnd.sdmx.structure+xml;version=2.1', params={'format': 'structuremessage'}).content)
    terms = query.casefold().split()
    flows = []
    for flow in root.iter(STRUCTURE + 'Dataflow'):
        title = flow.findtext(COMMON + 'Name', default='')
        flow_id = flow.get('id', '')
        if all(term in (title + ' ' + flow_id).casefold() for term in terms):
            flows.append({'id': flow_id, 'version': flow.get('version'),
                          'agency': flow.get('agencyID'), 'title': title})
    return flows


def get_dimensions(flow_id, version='latest'):
    flow_id, version = _segment(flow_id), _segment(version)
    root = ET.fromstring(_get(f'dataflow/STATSNZ/{flow_id}/{version}',
                              accept='application/vnd.sdmx.structure+xml;version=2.1',
                              params={'references': 'all', 'format': 'structuremessage'}).content)
    flows = [flow for flow in root.iter(STRUCTURE + 'Dataflow') if flow.get('id') == flow_id]
    if len(flows) != 1:
        raise ValueError('Stats NZ response did not identify one dataflow')
    ref = flows[0].find('.//' + STRUCTURE + 'Structure/Ref')
    structures = list(root.iter(STRUCTURE + 'DataStructure'))
    if ref is not None:
        structures = [s for s in structures if s.get('id') == ref.get('id')
                      and (not ref.get('version') or s.get('version') == ref.get('version'))
                      and (not ref.get('agencyID') or s.get('agencyID') == ref.get('agencyID'))]
    if len(structures) != 1:
        raise ValueError('Stats NZ response did not identify one data structure')
    lists = {(c.get('agencyID'), c.get('id'), c.get('version')): c for c in root.iter(STRUCTURE + 'Codelist')}
    dimlist = structures[0].find('.//' + STRUCTURE + 'DimensionList')
    if dimlist is None:
        raise ValueError('Stats NZ data structure lacks dimensions')
    dimensions = []
    for dim in dimlist.findall(STRUCTURE + 'Dimension'):
        enumeration = dim.find('.//' + STRUCTURE + 'Enumeration/Ref')
        codes = {}
        if enumeration is not None:
            codelist = lists.get((enumeration.get('agencyID'), enumeration.get('id'), enumeration.get('version')))
            if codelist is not None:
                codes = {c.get('id'): c.findtext(COMMON + 'Name', default=c.get('id'))
                         for c in codelist.findall(STRUCTURE + 'Code')}
        dimensions.append({'id': dim.get('id'), 'position': int(dim.get('position')), 'codes': codes})
    if not dimensions or any(not d['id'] for d in dimensions):
        raise ValueError('Stats NZ data structure lacks ordered dimensions')
    dimensions.sort(key=lambda d: d['position'])
    return {'id': flow_id, 'version': flows[0].get('version'),
            'title': flows[0].findtext(COMMON + 'Name', default=flow_id), 'dimensions': dimensions}


def _year_dimension(info):
    # Annual income tables use June reference periods labelled by year.
    if info.get("id") == "INC_INC_001":
        dim = next(d for d in info["dimensions"] if d["id"] == "PERIOD_INC_INC_001")
        if dim["codes"] and all(code == label.strip() + "06" and re.fullmatch(r"\d{6}", code)
                                for code, label in dim["codes"].items()):
            return dim
    # Only use a year code as a date when the published label confirms it.
    candidates = [d for d in info['dimensions'] if re.fullmatch(r'YEAR(?:_.+)?', d['id'], re.I)]
    if len(candidates) > 1:
        raise ValueError('Ambiguous Stats NZ year dimensions')
    if not candidates:
        return None
    dim = candidates[0]
    if not dim['codes'] or any(not re.fullmatch(r'[0-9]{4}', code) or label.strip() != code
                               for code, label in dim['codes'].items()):
        raise ValueError('Stats NZ year codes do not unambiguously identify calendar years')
    return dim


def series_parameters(flow_id, members, version='latest'):
    info = get_dimensions(flow_id, version)
    dims = info['dimensions']
    if not isinstance(members, dict):
        raise ValueError('Provide one code for every Stats NZ non-time dimension')
    year = _year_dimension(info) if any(d['id'] not in members for d in dims) else None
    expected = {d['id'] for d in dims if d is not year}
    if set(members) != expected:
        raise ValueError('Provide one code for every Stats NZ non-time dimension; omit the year dimension for annual series')
    codes = [members[d['id']] if d is not year else '' for d in dims]
    if any(not isinstance(c, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', c)
           for d, c in zip(dims, codes, strict=True) if d is not year):
        raise ValueError('Provide one valid Stats NZ code per dimension')
    for dim, code in zip(dims, codes, strict=True):
        if dim is not year and dim['codes'] and code not in dim['codes']:
            raise ValueError(f"Unknown code {code!r} for {dim['id']}")
    title = ' · '.join([info['title'], *(d['codes'].get(c, c) for d, c in zip(dims, codes, strict=True) if d is not year)])
    return title, {'flow_id': flow_id, 'version': info['version'], 'key': '.'.join(codes)}


def single_series(flow_id, version, key):
    flow_id, version = _segment(flow_id), _segment(version)
    info = get_dimensions(flow_id, version)
    dims = info['dimensions']
    if not isinstance(key, str):
        raise ValueError('Invalid Stats NZ series key')
    codes = key.split('.')
    if len(codes) != len(dims):
        raise ValueError('Stats NZ series key does not match dimension count')
    year = _year_dimension(info) if '' in codes else None
    if any((not c and d is not year) or (c and not re.fullmatch(r'[A-Za-z0-9_-]+', c))
           for d, c in zip(dims, codes, strict=True)) or (year is not None and codes[dims.index(year)] != ''):
        raise ValueError('Stats NZ download requires one code per non-time dimension')
    selected = {d['id']: c for d, c in zip(dims, codes, strict=True) if d is not year}
    response = _get(f'data/STATSNZ,{flow_id},{version}/{key}', accept=CSV,
                    params={'dimensionAtObservation': 'AllDimensions'})
    reader = csv.DictReader(io.StringIO(response.text.lstrip('\ufeff')))
    time_column = year['id'] if year else 'TIME_PERIOD'
    if not reader.fieldnames or not {time_column, 'OBS_VALUE', *selected} <= set(reader.fieldnames):
        raise ValueError('Unexpected Stats NZ CSV response')
    rows, seen = list(reader), set()
    for row in rows:
        if any(row.get(k) != v for k, v in selected.items()):
            raise ValueError('Stats NZ response does not match selected dimensions')
        if year:
            if row[time_column] not in year['codes']:
                raise ValueError('Unknown Stats NZ year code in response')
            row['TIME_PERIOD'] = year['codes'][row[time_column]].strip()
        day = period_date(row['TIME_PERIOD'])
        if day in seen:
            raise ValueError(f'Duplicate Stats NZ period: {day}')
        seen.add(day)
    return info, selected, rows
