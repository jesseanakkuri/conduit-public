"""SDMX 2.1 data structures and positional series keys."""

import csv
import io
import re
from xml.etree import ElementTree as ET

from .ecb import COMMON, STRUCTURE, _name
from .insee_fr import period_date as _period_date

STRUCTURE_XML = 'application/vnd.sdmx.structure+xml;version=2.1'


def flow_info(flow):
    ref = flow.find(STRUCTURE + 'Structure/Ref')
    description = flow.findtext(COMMON + 'Description')
    return {'id': flow.get('id'), 'agency': flow.get('agencyID'), 'version': flow.get('version'),
            'title': _name(flow, flow.get('id')), 'description': description,
            'structure': ref.attrib if ref is not None else None}


def _identity(element):
    return tuple(element.get(field) for field in ('agencyID', 'id', 'version'))


def parse_structure(payload, agency, flow_id, version, *, source):
    root = ET.fromstring(payload)
    flows = [flow for flow in root.iter(STRUCTURE + 'Dataflow')
             if flow.get('agencyID') == agency and flow.get('id') == flow_id
             and (version is None or flow.get('version') == version)]
    if len(flows) != 1:
        raise ValueError(f'{source} response did not identify the requested dataflow')
    info = flow_info(flows[0])
    structures = {_identity(node): node for node in root.iter(STRUCTURE + 'DataStructure')}
    ref = info['structure']
    structure = structures.get(_identity(ref)) if ref else None
    if structure is None:
        raise ValueError(f'{source} response lacks the referenced data structure')

    codelists = {_identity(node): node for node in root.iter(STRUCTURE + 'Codelist')}

    concepts = {
        (*_identity(scheme), concept.get('id')): concept
        for scheme in root.iter(STRUCTURE + 'ConceptScheme')
        for concept in scheme.findall(STRUCTURE + 'Concept')
    }

    def codes(component):
        enumeration = component.find(f'{STRUCTURE}LocalRepresentation/{STRUCTURE}Enumeration/Ref')
        if enumeration is None:
            identity = component.find(STRUCTURE + 'ConceptIdentity/Ref')
            if identity is not None:
                concept = concepts.get(tuple(identity.get(name) for name in (
                    'agencyID', 'maintainableParentID', 'maintainableParentVersion', 'id'
                )))
                if concept is not None:
                    enumeration = concept.find(f'{STRUCTURE}CoreRepresentation/{STRUCTURE}Enumeration/Ref')
        codelist = codelists.get(_identity(enumeration)) if enumeration is not None else None
        return {} if codelist is None else {
            code.get('id'): _name(code, code.get('id'))
            for code in codelist.findall(STRUCTURE + 'Code')
        }

    components = structure.find(STRUCTURE + 'DataStructureComponents')
    if components is None:
        raise ValueError(f'{source} response lacks data structure components')
    dimensions = [
        {'id': dim.get('id'), 'position': int(dim.get('position', '-1')), 'codes': codes(dim)}
        for dim in components.findall(f"{STRUCTURE}DimensionList/{STRUCTURE}Dimension")
    ]
    positions = {dim['position'] for dim in dimensions}
    if (not dimensions or positions not in (set(range(len(dimensions))), set(range(1, len(dimensions) + 1)))
            or None in {dim['id'] for dim in dimensions}
            or len({dim['id'] for dim in dimensions}) != len(dimensions)):
        raise ValueError(f'{source} response lacks ordered series dimensions')
    dimensions.sort(key=lambda dim: dim['position'])
    attributes = {attr.get('id'): codes(attr)
                  for attr in components.findall(f"{STRUCTURE}AttributeList/{STRUCTURE}Attribute")}
    return {**info, 'dimensions': dimensions, 'attributes': attributes}


def series_key(info, members, *, source):
    dims = info['dimensions']
    if set(members) != {dim['id'] for dim in dims}:
        raise ValueError(f'Provide one code for every {source} non-time dimension')
    selected = []
    for dim in dims:
        code = members[dim['id']]
        if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', code):
            raise ValueError(f'Provide one valid {source} code per dimension')
        if dim['codes'] and code not in dim['codes']:
            raise ValueError(f"Unknown {source} code {code!r} for {dim['id']}")
        selected.append(code)
    return '.'.join(selected)



def period_date(period):
    """Normalize SDMX reporting months, years, and semesters to start dates."""
    month = re.fullmatch(r'(\d{4})-M(\d{2})', period)
    if month:
        return _period_date(f'{month[1]}-{month[2]}')
    year = re.fullmatch(r'(\d{4})-A1', period)
    if year:
        return _period_date(year[1])
    half = re.fullmatch(r'(\d{4})-S([12])', period)
    if half:
        return _period_date(f'{half[1]}-' + ('01' if half[2] == '1' else '07'))
    return _period_date(period)


def read_series_csv(text, info, keys, *, source, allow_dataset_attributes=False):
    """Validate and group flat SDMX CSV rows by exact series key."""
    dimensions = [dim['id'] for dim in info['dimensions']]
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    if not reader.fieldnames or not {'DATAFLOW', 'TIME_PERIOD', 'OBS_VALUE', *dimensions} <= set(reader.fieldnames):
        raise ValueError(f'Unexpected {source} CSV response')

    identity = f"{info['agency']}:{info['id']}({info['version']})"
    rows = {key: [] for key in keys}
    seen = set()
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f'Malformed {source} observation row')
        if (allow_dataset_attributes and row['DATAFLOW'] == identity
                and not row['TIME_PERIOD'] and not row['OBS_VALUE']):
            continue
        key = '.'.join(row[dim] for dim in dimensions)
        if row['DATAFLOW'] != identity or key not in rows:
            raise ValueError(f'{source} response does not match the requested flow and series')
        period = period_date(row['TIME_PERIOD'])
        if (key, period) in seen:
            raise ValueError(f'Duplicate {source} period for {key}: {period}')
        seen.add((key, period))
        rows[key].append(row)
    return rows
