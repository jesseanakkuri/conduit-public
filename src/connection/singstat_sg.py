"""SingStat Table Builder time-series discovery and downloads."""

import re
from datetime import date

import requests

from config.url_path import SINGSTAT_API_URL as BASE

HEADERS = {'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'}
MONTHS = {name: i for i, name in enumerate(('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'), 1)}


def _resource(resource_id):
    if not isinstance(resource_id, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', resource_id):
        raise ValueError('Invalid SingStat resource ID')
    return resource_id


def _get(path, params=None):
    response = requests.get(f'{BASE}/{path}', headers=HEADERS, params=params, timeout=60)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get('StatusCode') != 200 or not isinstance(payload.get('Data'), dict):
        raise ValueError('SingStat API returned an error or unexpected response')
    return payload['Data']


def search_tables(keyword):
    data = _get('resourceid', {'keyword': keyword, 'searchOption': 'all'})
    records = data.get('records')
    if not isinstance(records, list):
        raise ValueError('Unexpected SingStat catalogue response')
    return records


def get_metadata(resource_id):
    records = _get('metadata/' + _resource(resource_id)).get('records')
    if not isinstance(records, dict) or records.get('id') != resource_id or not isinstance(records.get('row'), list):
        raise ValueError('Unexpected SingStat metadata response')
    return records


def search_timeseries(query):
    if re.fullmatch(r'[A-Za-z][0-9]+', query):
        tables = [{'id': query, 'tableType': 'time series'}]
    else:
        tables = search_tables(query)
    for table in tables:
        if table.get('tableType', '').casefold() != 'time series':
            continue
        metadata = get_metadata(table['id'])
        for row in metadata['row']:
            number = row.get('seriesNo')
            if not isinstance(number, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', number):
                continue
            yield metadata['title'] + ' · ' + row['rowText'], {'resource_id': table['id'], 'series_no': number}


def get_series(resource_id, series_no):
    _resource(resource_id)
    if not isinstance(series_no, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', series_no):
        raise ValueError('Invalid SingStat series number')
    data = _get('tabledata/' + resource_id, {'seriesNoORrowNo': series_no})
    rows = data.get('row')
    if data.get('id') != resource_id or not isinstance(rows, list) or len(rows) != 1 or rows[0].get('seriesNo') != series_no:
        raise ValueError('SingStat response does not identify exactly the selected series')
    row = rows[0]
    if not isinstance(row.get('columns'), list):
        raise ValueError('Unexpected SingStat observations')
    seen, observations = set(), []
    for item in row['columns']:
        day = period_date(item['key'])
        if day in seen:
            raise ValueError(f'Duplicate SingStat period: {day}')
        seen.add(day)
        raw = item['value']
        if isinstance(raw, str):
            raw = raw.strip()
            if raw in ('', '-', 'na', 'n.a.', 'N.A.', 'NA', '..', '...'):
                raw = None
            elif ',' in raw:
                if not re.fullmatch(r'-?\d{1,3}(?:,\d{3})+(?:\.\d+)?', raw):
                    raise ValueError('Unexpected SingStat value')
                raw = raw.replace(',', '')
        observations.append((day, raw))
    return data, row, observations


def period_date(period):
    if not isinstance(period, str):
        raise ValueError('Invalid SingStat period')
    if re.fullmatch(r'\d{4}', period):
        return date(int(period), 1, 1).isoformat()
    match = re.fullmatch(r'(\d{4}) (\d)Q', period)
    if match and match[2] in '1234':
        return date(int(match[1]), (int(match[2])-1)*3+1, 1).isoformat()
    match = re.fullmatch(r'(\d{4}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)', period)
    if match:
        return date(int(match[1]), MONTHS[match[2]], 1).isoformat()
    match = re.fullmatch(r'(\d{4}) ([12])H', period)
    if match:
        return date(int(match[1]), 1 if match[2] == '1' else 7, 1).isoformat()
    raise ValueError(f'Unsupported SingStat period: {period!r}')


def metadata(resource_id, series_no):
    info = get_metadata(resource_id)
    rows = [r for r in info['row'] if r.get('seriesNo') == series_no]
    if len(rows) != 1:
        raise ValueError('SingStat metadata does not identify exactly one series')
    return info, rows[0]
