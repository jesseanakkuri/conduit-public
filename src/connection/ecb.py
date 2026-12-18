"""European Central Bank SDMX dataflow discovery and single-series downloads."""

import csv
import io
import re
from xml.etree import ElementTree as ET

import requests

from config.url_path import ECB_API_URL as BASE
from .insee_fr import period_date

STRUCTURE = '{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure}'
COMMON = '{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common}'
XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'


def _segment(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*', value):
        raise ValueError(f'Invalid ECB identifier: {value!r}')
    return value


def _get(path, *, params=None, accept='application/vnd.sdmx.structure+xml;version=2.1'):
    response = requests.get(f'{BASE}/{path}', params=params, headers={'Accept': accept}, timeout=90)
    response.raise_for_status()
    return response


def _name(element, default=''):
    names = element.findall(COMMON + 'Name')
    return next((n.text for n in names if n.get(XML_LANG) == 'en' and n.text),
                next((n.text for n in names if n.text), default))


def search_dataflows(query=''):
    root = ET.fromstring(_get('dataflow/ECB/all/latest').content)
    terms = query.casefold().split()
    result = []
    for flow in root.iter(STRUCTURE + 'Dataflow'):
        flow_id, title = flow.get('id', ''), _name(flow)
        if all(t in (flow_id + ' ' + title).casefold() for t in terms):
            ref = flow.find('.//' + STRUCTURE + 'Structure/Ref')
            result.append({'id': flow_id, 'title': title, 'agency': flow.get('agencyID'),
                           'version': flow.get('version'), 'dsd_id': ref.get('id') if ref is not None else None})
    return result


def get_dimensions(flow_id, version='latest'):
    flow_id, version = _segment(flow_id), _segment(version)
    root = ET.fromstring(_get(f'dataflow/ECB/{flow_id}/{version}', params={'references': 'all'}).content)
    flows = [f for f in root.iter(STRUCTURE + 'Dataflow') if f.get('id') == flow_id]
    if len(flows) != 1:
        raise ValueError('ECB response did not identify one dataflow')
    ref = flows[0].find('.//' + STRUCTURE + 'Structure/Ref')
    if ref is None:
        raise ValueError('ECB dataflow lacks a data structure reference')
    structures = [s for s in root.iter(STRUCTURE + 'DataStructure') if s.get('id') == ref.get('id')
                  and (not ref.get('agencyID') or s.get('agencyID') == ref.get('agencyID'))
                  and (not ref.get('version') or s.get('version') == ref.get('version'))]
    if len(structures) != 1:
        raise ValueError('ECB response did not identify one data structure')
    lists = {(c.get('agencyID'), c.get('id'), c.get('version')): c for c in root.iter(STRUCTURE + 'Codelist')}
    dimlist = structures[0].find('.//' + STRUCTURE + 'DimensionList')
    if dimlist is None:
        raise ValueError('ECB data structure lacks dimensions')
    dimensions = []
    for dim in dimlist.findall(STRUCTURE + 'Dimension'):
        enumeration = dim.find('.//' + STRUCTURE + 'Enumeration/Ref')
        codes = {}
        if enumeration is not None:
            cl = lists.get((enumeration.get('agencyID'), enumeration.get('id'), enumeration.get('version')))
            if cl is not None:
                codes = {c.get('id'): _name(c, c.get('id')) for c in cl.findall(STRUCTURE + 'Code')}
        try:
            dimensions.append({'id': dim.get('id'), 'position': int(dim.get('position')), 'codes': codes})
        except (ValueError, TypeError) as exc:
            raise ValueError('ECB data structure lacks ordered dimensions') from exc
    if not dimensions or any(not d['id'] for d in dimensions) or len({d['position'] for d in dimensions}) != len(dimensions):
        raise ValueError('ECB data structure lacks ordered dimensions')
    dimensions.sort(key=lambda d: d['position'])
    return {'id': flow_id, 'version': flows[0].get('version'), 'title': _name(flows[0], flow_id), 'dimensions': dimensions}


def series_parameters(flow_id, members):
    info = get_dimensions(flow_id)
    dims = info['dimensions']
    if not isinstance(members, dict) or set(members) != {d['id'] for d in dims}:
        raise ValueError('Provide one code for every ECB non-time dimension')
    codes = [members[d['id']] for d in dims]
    for dim, code in zip(dims, codes, strict=True):
        if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', code):
            raise ValueError('Provide one valid ECB code per dimension')
        if dim['codes'] and code not in dim['codes']:
            raise ValueError(f"Unknown ECB code {code!r} for {dim['id']}")
    if not info['version']:
        raise ValueError('ECB dataflow lacks a version')
    title = ' · '.join([info['title'], *(d['codes'].get(c, c) for d, c in zip(dims, codes, strict=True))])
    return title, {'flow_id': flow_id, 'version': info['version'], 'key': '.'.join(codes)}


def single_series(flow_id, version, key):
    flow_id, version = _segment(flow_id), _segment(version)
    info = get_dimensions(flow_id, version)
    dims = info['dimensions']
    if not isinstance(key, str):
        raise ValueError('Invalid ECB series key')
    codes = key.split('.')
    if len(codes) != len(dims) or any(not re.fullmatch(r'[A-Za-z0-9_-]+', c) for c in codes):
        raise ValueError('ECB download requires one code per dimension')
    selected = dict(zip((d['id'] for d in dims), codes, strict=True))
    response = _get(f'data/ECB,{flow_id},{version}/{key}', params={'format': 'csvdata'}, accept='text/csv')
    reader = csv.DictReader(io.StringIO(response.text.lstrip('\ufeff')))
    if not reader.fieldnames or not {'TIME_PERIOD', 'OBS_VALUE', *selected} <= set(reader.fieldnames):
        raise ValueError('Unexpected ECB CSV response')
    rows, seen = list(reader), set()
    if not rows:
        raise ValueError('No observations for ECB selection')
    for row in rows:
        if any(row.get(k) != v for k, v in selected.items()):
            raise ValueError('ECB response does not match selected dimensions')
        day = period_date(row['TIME_PERIOD'])
        if day in seen:
            raise ValueError(f'Duplicate ECB period: {day}')
        seen.add(day)
    return info, selected, rows
