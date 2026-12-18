"""Ireland CSO PxStat catalogue and JSON-stat series."""

import json
import re
from math import prod

import requests
from .pxweb import period_date

from config.url_path import CSO_IE_API_URL as BASE



def _get(method, *parts):
    response = requests.get(BASE + method + ''.join('/' + p for p in parts), timeout=120)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError('Unexpected CSO response')
    if 'data' in data and isinstance(data['data'], dict):
        data = data['data']
    return data


def _matrix(matrix):
    if not isinstance(matrix, str) or not re.fullmatch(r'[A-Za-z0-9_]+', matrix):
        raise ValueError('Invalid CSO matrix code')
    return matrix


def search_tables(query, limit=10):
    collection = _get('ReadCollection')
    items = collection.get('link', {}).get('item', [])
    return [item for item in items if query.casefold() in (item.get('label', '') + ' ' + item.get('extension', {}).get('matrix', '')).casefold()][:limit]


def get_metadata(matrix):
    return _get('ReadMetadata', _matrix(matrix), 'en')


def get_data(matrix):
    return _get('ReadDataset', _matrix(matrix), 'JSON-stat', '2.0', 'en')


def _indices(data, dimensions):
    ids, sizes = data['id'], data['size']
    time = data.get('role', {}).get('time', [])
    if len(time) != 1 or len(ids) != len(sizes) or set(ids) - set(time) != set(dimensions):
        raise ValueError('Select every non-time CSO dimension')
    positions, labels = {}, []
    for key, size in zip(ids, sizes, strict=True):
        cat = data['dimension'][key]['category']
        index = cat['index']
        index = {v: i for i, v in enumerate(index)} if isinstance(index, list) else index
        if len(index) != size or sorted(index.values()) != list(range(size)):
            raise ValueError('Invalid CSO category index')
        if key != time[0]:
            code = dimensions[key]
            if code not in index:
                raise ValueError(f'Unknown CSO code {code!r} for {key}')
            positions[key] = index[code]
            labels.append(cat.get('label', {}).get(code, code))
    return time[0], positions, labels


def selection(matrix, dimensions):
    data = get_metadata(matrix)
    _, _, labels = _indices(data, dimensions)
    return ' · '.join([data.get('label', matrix), *labels]), data


def get_timeseries(matrix, dimensions):
    data = get_data(matrix)
    time, positions, _ = _indices(data, dimensions)
    ids, sizes = data['id'], data['size']
    index = data['dimension'][time]['category']['index']
    periods = sorted(index, key=index.get) if isinstance(index, dict) else index
    values = data['value']
    if not isinstance(values, (list, dict)) or (isinstance(values, list) and len(values) != prod(sizes)):
        raise ValueError('Unexpected CSO observation count')
    result, seen = [], set()
    for i, period in enumerate(periods):
        offset = 0
        for key, size in zip(ids, sizes, strict=True):
            offset = offset * size + (i if key == time else positions[key])
        try:
            day = period_date(period)
        except ValueError:
            label = data['dimension'][time]['category'].get('label', {}).get(period)
            if not isinstance(label, str):
                raise ValueError(f'Unsupported CSO period: {period!r}') from None
            day = period_date(label)
        if day in seen:
            raise ValueError('Duplicate CSO period')
        seen.add(day)
        result.append((day, values.get(str(offset)) if isinstance(values, dict) else values[offset]))
    return result


def identifier(matrix, dimensions):
    return matrix + ':' + json.dumps(dimensions, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
