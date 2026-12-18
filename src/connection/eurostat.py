"""Eurostat JSON-stat single-series queries."""

import json
import re
from urllib.parse import quote
import requests
from .insee_fr import period_date

from config.url_path import EUROSTAT_API_URL as BASE



def get_data(dataset_id, dimensions):
    if not re.fullmatch(r'[A-Za-z0-9_]+', dataset_id) or not isinstance(dimensions, dict) or not dimensions:
        raise ValueError('Provide a Eurostat dataset and dimension codes')
    if any(not isinstance(k, str) or not re.fullmatch(r'[A-Za-z0-9_]+', k) or not isinstance(v, str) or not v for k, v in dimensions.items()):
        raise ValueError('Invalid Eurostat dimension selection')
    response = requests.get(f'{BASE}/{quote(dataset_id)}', params={'lang': 'EN', **dimensions}, timeout=60)
    response.raise_for_status()
    data = response.json()
    ids, sizes = data['id'], data['size']
    if len(ids) != len(sizes) or 'time' not in ids or set(ids) - {'time'} != set(dimensions):
        raise ValueError('Eurostat selection must specify every non-time dimension')
    for key, size in zip(ids, sizes, strict=True):
        index = data['dimension'][key]['category']['index']
        if len(index) != size or (key != 'time' and (size != 1 or dimensions[key] not in index)):
            raise ValueError('Eurostat response does not match selected series')
    return data


def metadata(dataset_id, dimensions):
    data = get_data(dataset_id, dimensions)
    labels = [data['dimension'][key]['category'].get('label', {}).get(dimensions[key], dimensions[key])
              for key in data['id'] if key != 'time']
    return ' · '.join([data['label'], *labels]), data


def get_timeseries(dataset_id, dimensions):
    data = get_data(dataset_id, dimensions)
    index = data['dimension']['time']['category']['index']
    periods = sorted(index, key=index.get) if isinstance(index, dict) else index
    values = data['value']
    if not isinstance(values, (list, dict)) or (isinstance(values, list) and len(values) != len(periods)):
        raise ValueError('Unexpected Eurostat values')
    result, seen = [], set()
    for i, period in enumerate(periods):
        day = period_date(period)
        if day in seen:
            raise ValueError('Duplicate Eurostat period')
        seen.add(day)
        result.append((day, values.get(str(i)) if isinstance(values, dict) else values[i]))
    return result


def identifier(dataset_id, dimensions):
    return dataset_id + ':' + json.dumps(dimensions, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
