"""Statistics Austria's keyless OGD catalogue and dataset resources."""

import csv
from html.parser import HTMLParser
from io import StringIO
import re
import requests

from config.url_path import STATISTIK_AT_API_URL as BASE



class _Catalog(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == 'href' and value:
                match = re.search(r'(?:dataset=|/data/)([A-Za-z0-9_-]+)', value)
                if match and match.group(1) not in self.ids:
                    self.ids.append(match.group(1))


def _id(dataset_id):
    if not isinstance(dataset_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', dataset_id):
        raise ValueError('Invalid Austrian OGD dataset ID')
    return dataset_id


def list_datasets():
    response = requests.get(BASE + '/web/catalog.jsp', timeout=120)
    response.raise_for_status()
    parser = _Catalog()
    parser.feed(response.text)
    return parser.ids


def get_metadata(dataset_id):
    response = requests.get(BASE + '/ogd/json', params={'dataset': _id(dataset_id)}, timeout=120)
    response.raise_for_status()
    return response.json()


def get_data(dataset_id):
    response = requests.get(BASE + '/data/' + _id(dataset_id) + '.csv', timeout=120)
    response.raise_for_status()
    response.encoding = 'utf-8-sig'
    return list(csv.DictReader(StringIO(response.text), delimiter=';'))


def get_classification(dataset_id, column):
    """Read the OGD classification file for a fact column."""
    _id(dataset_id)
    if not isinstance(column, str) or not re.fullmatch(r'C-[A-Za-z0-9_-]+', column):
        raise ValueError('Invalid OGD classification column')
    response = requests.get(f'{BASE}/data/{dataset_id}_{column}.csv', timeout=120)
    response.raise_for_status()
    response.encoding = 'utf-8-sig'
    return list(csv.DictReader(StringIO(response.text), delimiter=';'))


def selection(dataset_id, time_column, value_column, dimensions, frequency=None):
    from .statbel_be import period_date

    _id(dataset_id)
    if frequency not in (None, 'annual', 'quarterly', 'monthly', 'daily'):
        raise ValueError('Invalid OGD frequency')
    if not isinstance(dimensions, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in dimensions.items()):
        raise ValueError('OGD dimensions must map column names to codes')
    if not isinstance(time_column, str) or not isinstance(value_column, str) or time_column == value_column or {time_column, value_column} & dimensions.keys():
        raise ValueError('Select distinct time and value columns')
    facts = get_data(dataset_id)
    if not facts or not isinstance(facts[0], dict):
        raise ValueError('No OGD facts')
    columns = set(facts[0])
    other_columns = {c for c in columns - {time_column, value_column} if not c.startswith('F-')}
    if not {time_column, value_column} <= columns or set(dimensions) != other_columns or any(set(row) != columns for row in facts):
        raise ValueError('Select every remaining OGD column; inspect the CSV first')
    rows = [row for row in facts if all(row[k] == v for k, v in dimensions.items())]
    if not rows:
        raise ValueError('No observations for OGD selection')
    labels = None
    result, seen, frequencies = [], set(), set()
    for row in rows:
        try:
            day, row_frequency = period_date(row[time_column])
        except ValueError:
            if labels is None:
                labels = {item['code']: item.get('en_name') or item.get('name') for item in get_classification(dataset_id, time_column)}
            if row[time_column] not in labels:
                raise ValueError('Missing OGD time classification') from None
            label = labels[row[time_column]].strip()
            match = re.fullmatch(r'([1-4])(?:\.|st|nd|rd|th)\s*(?:quarter|quartal)\s+(\d{4})', label, re.I)
            if match:
                from datetime import date
                day = date(int(match[2]), 3 * (int(match[1]) - 1) + 1, 1).isoformat()
                row_frequency = 'quarterly'
            else:
                day, row_frequency = period_date(label)
        if frequency is not None and row_frequency != frequency:
            continue
        if day in seen:
            raise ValueError('Duplicate OGD period')
        seen.add(day)
        frequencies.add(row_frequency)
        raw = row[value_column].strip()
        if raw in ('', '.', '..', '...', ':', '-'): value = None
        elif re.fullmatch(r'[+-]?\d+(?:,\d+)?', raw): value = raw.replace(',', '.')
        else: raise ValueError(f'Unsupported OGD value: {raw!r}')
        result.append((day, value))
    if not result or len(frequencies) != 1:
        raise ValueError('OGD selection contains mixed frequencies')
    meta = get_metadata(dataset_id)
    title = ' · '.join([meta.get('title', dataset_id), value_column, *[f'{k}={v}' for k, v in sorted(dimensions.items())]])
    evidence = {'dataset': meta, 'time_column': time_column, 'value_column': value_column, 'dimensions': dimensions, 'frequency': frequency}
    return title, evidence, result, next(iter(frequencies))


def identifier(dataset_id, time_column, value_column, dimensions, frequency=None):
    import json
    parts = [dataset_id, time_column, value_column, dimensions]
    if frequency is not None: parts.append(frequency)
    return json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
