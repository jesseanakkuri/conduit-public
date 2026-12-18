"""Hong Kong C&SD Web Tables and DATA.GOV.HK catalogue."""

import json
import re
from datetime import date
from urllib.parse import parse_qs, urlparse

import requests

from config.url_path import HK_CATALOG_URL as CATALOG
from config.url_path import CENSTATD_API_URL as API

HEADERS = {'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'}


def _table_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{3}-\d{5}', value):
        raise ValueError('Invalid C&SD web table ID')
    return value


def search_tables(query, *, limit=25, offset=0):
    if not isinstance(query, str) or not query.strip() or not 1 <= limit <= 100 or offset < 0:
        raise ValueError('Provide a search query, limit 1–100, and nonnegative offset')
    response = requests.get(CATALOG, params={'q': query, 'fq': 'organization:hk-censtatd', 'rows': limit, 'start': offset}, headers=HEADERS, timeout=60)
    response.raise_for_status()
    payload = response.json()
    if payload.get('success') is not True or not isinstance(payload.get('result', {}).get('results'), list):
        raise ValueError('Unexpected DATA.GOV.HK search response')
    found = []
    for item in payload['result']['results']:
        ids = set()
        for resource in item.get('resources', []):
            url = urlparse(resource.get('url') or '')
            if url.hostname == 'www.censtatd.gov.hk' and url.path.endswith('/web_table.html'):
                for table_id in parse_qs(url.query).get('id', []):
                    if re.fullmatch(r'\d{3}-\d{5}', table_id):
                        ids.add(table_id)
        for table_id in sorted(ids):
            found.append({'id': table_id, 'title': item.get('title'), 'dataset': item.get('name')})
    return found


def get_table(table_id):
    response = requests.get(API, params={'id': _table_id(table_id), 'lang': 'en', 'full_series': '1'}, headers=HEADERS, timeout=90)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get('header'), dict) or payload['header'].get('status', {}).get('code') != 0 or not isinstance(payload.get('dataSet'), list):
        raise ValueError('C&SD API returned an error or unexpected response')
    if any(not isinstance(row, dict) or not {'sv', 'svDesc', 'freq', 'period', 'figure'} <= row.keys() for row in payload['dataSet']):
        raise ValueError('Unexpected C&SD observations')
    return payload


def _dimensions(row):
    excluded = {'sv', 'svDesc', 'freq', 'period', 'figure', 'sd_value'}
    return {k: v for k, v in row.items() if k not in excluded and not k.endswith('Desc')}


def _variants(payload):
    variants = {}
    for row in payload['dataSet']:
        dimensions = _dimensions(row)
        key = json.dumps([row['sv'], row['svDesc'], row['freq'], dimensions], sort_keys=True, ensure_ascii=False)
        labels = {k: row.get(k + 'Desc', v) for k, v in dimensions.items()}
        variants[key] = {'sv': row['sv'], 'svDesc': row['svDesc'], 'freq': row['freq'], 'dimensions': dimensions, 'labels': labels}
    return [variants[k] for k in sorted(variants)]


def list_series(table_id):
    return _variants(get_table(table_id))


def search_timeseries(table_id, members=None):
    members = members or {}
    payload = get_table(table_id)
    for variant in _variants(payload):
        selection = {k: variant[k] for k in ('sv', 'svDesc', 'freq')}
        selection.update(variant['dimensions'])
        if all(selection.get(k) == v for k, v in members.items()):
            labels = list(variant['labels'].values())
            title = ' · '.join([payload['header']['title'], variant['sv'], variant['svDesc'], variant['freq'], *labels])
            yield title, {'table_id': table_id, 'sv': variant['sv'], 'sv_desc': variant['svDesc'],
                          'freq': variant['freq'], 'dimensions': variant['dimensions']}


def period_date(period, freq):
    if not isinstance(period, str):
        raise ValueError('Invalid C&SD period')
    if freq == 'Y' and re.fullmatch(r'\d{4}', period):
        return date(int(period), 1, 1).isoformat()
    if freq in ('M', 'M3M', 'Q') and re.fullmatch(r'\d{6}', period):
        year, month = int(period[:4]), int(period[4:])
        if freq == 'Q':
            if month not in (3, 6, 9, 12):
                raise ValueError('Invalid C&SD quarter')
            month -= 2
        return date(year, month, 1).isoformat()
    raise ValueError(f'Unsupported C&SD period or frequency: {period!r} {freq!r}')


def selection(table_id, sv, sv_desc, freq, dimensions=None):
    if not all(isinstance(v, str) and v for v in (sv, sv_desc, freq)):
        raise ValueError('Provide C&SD variable, presentation and frequency')
    dimensions = dimensions or {}
    if not isinstance(dimensions, dict):
        raise ValueError('C&SD dimensions must be a dictionary')
    payload = get_table(table_id)
    rows = [r for r in payload['dataSet'] if r['sv'] == sv and r['svDesc'] == sv_desc and r['freq'] == freq and _dimensions(r) == dimensions]
    if not rows:
        raise ValueError('C&SD series not found')
    seen, observations = set(), []
    for row in rows:
        day = period_date(row['period'], freq)
        if day in seen:
            raise ValueError(f'Duplicate C&SD period: {day}')
        seen.add(day)
        value = row['figure']
        if value == '' or value is None:
            value = None
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('Unexpected C&SD observation value')
        observations.append((day, value))
    evidence = {'header': payload['header'], 'selection': {'sv': sv, 'svDesc': sv_desc, 'freq': freq, 'dimensions': dimensions},
                'observation_flags': [{'period': r['period'], 'sd_value': r['sd_value']} for r in rows if r.get('sd_value')]}
    if freq == 'M3M':
        evidence['period_convention'] = 'Three-month periods labelled by the first day of their ending month.'
    labels = [rows[0].get(k + 'Desc', v) for k, v in dimensions.items()]
    title = ' · '.join([payload['header']['title'], sv, sv_desc, freq, *labels])
    return title, observations, evidence


def identifier(table_id, sv, sv_desc, freq, dimensions=None):
    return json.dumps([table_id, sv, sv_desc, freq, dimensions or {}], ensure_ascii=False, separators=(',', ':'))
