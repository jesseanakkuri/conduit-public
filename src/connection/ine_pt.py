"""Statistics Portugal INE indicator catalogue, metadata and observations."""

import re
import xml.etree.ElementTree as ET
import requests

from config.url_path import INE_PT_API_URL as BASE



def _code(code):
    if not isinstance(code, str) or not re.fullmatch(r'\d+', code):
        raise ValueError('Invalid INE indicator code')
    return code


def get_catalog():
    response = requests.get(BASE + 'xml_indic.jsp', params={'opc': 2, 'lang': 'EN'}, timeout=120)
    response.raise_for_status()
    return ET.fromstring(response.content)


def get_metadata(code):
    response = requests.get(BASE + 'json_indicador/pindicaMeta.jsp', params={'varcd': _code(code), 'lang': 'EN'}, timeout=120)
    response.raise_for_status()
    return response.json()


def get_data(code, dimensions=None):
    params = {'op': 2, 'varcd': _code(code), 'lang': 'EN', 'Dim1': 'T'}
    for key, value in (dimensions or {}).items():
        if key == 'geocod': params['Dim2'] = value
        elif re.fullmatch(r'dim_(?:[3-9]|[1-9]\d+)', key): params['Dim' + key[4:]] = value
        else: raise ValueError('Invalid INE dimension')
    response = requests.get(BASE + 'json_indicador/pindica.jsp', params=params, timeout=120)
    response.raise_for_status()
    return response.json()


def _record(payload):
    if isinstance(payload, list) and len(payload) == 1:
        payload = payload[0]
    if not isinstance(payload, dict):
        raise ValueError('Unexpected INE response')
    return payload


def _period(label):
    from datetime import date
    from .statbel_be import period_date
    try:
        return period_date(label)
    except ValueError:
        pass
    text = str(label).strip().casefold()
    months = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')
    match = re.fullmatch(r'([a-z]+)\s+(?:of\s+)?(\d{4})', text)
    if match and match[1] in months:
        return date(int(match[2]), months.index(match[1]) + 1, 1).isoformat(), 'monthly'
    match = re.fullmatch(r'(?:([1-4])(?:st|nd|rd|th)?\s+quarter\s+(?:of\s+)?(\d{4})|(\d{4})\s*[- ]?q([1-4]))', text)
    if match:
        quarter, year = (match[1], match[2]) if match[1] else (match[4], match[3])
        return date(int(year), 3 * (int(quarter) - 1) + 1, 1).isoformat(), 'quarterly'
    raise ValueError(f'Unsupported INE period: {label!r}')


def selection(code, dimensions):
    _code(code)
    if not isinstance(dimensions, dict) or any(not re.fullmatch(r'geocod|dim_(?:[3-9]|[1-9]\d+)', k) or not isinstance(v, str) or not v for k, v in dimensions.items()):
        raise ValueError('Select INE geocod and dim_N codes')
    meta = _record(get_metadata(code))
    descriptions = meta.get('Dimensoes', {}).get('Descricao_Dim')
    if not isinstance(descriptions, list) or not descriptions:
        raise ValueError('INE metadata has no dimension descriptions')
    numbers = {int(d['dim_num']) for d in descriptions}
    expected = {('geocod' if n == 2 else f'dim_{n}') for n in numbers if n != 1}
    if 1 not in numbers or set(dimensions) != expected:
        raise ValueError('Select every non-time INE dimension')
    data = _record(get_data(code, dimensions))
    periods = data.get('Dados')
    if not isinstance(periods, dict) or not periods:
        raise ValueError('INE returned no observations')
    result, seen, frequencies = [], set(), set()
    for period, rows in periods.items():
        if not isinstance(rows, list):
            raise ValueError('Unexpected INE observations')
        selected = [row for row in rows if all(row.get(k) == v for k, v in dimensions.items())]
        if len(selected) > 1:
            raise ValueError('Duplicate INE observations for period')
        if not selected:
            continue
        day, frequency = _period(period)
        if day in seen:
            raise ValueError('Duplicate INE period')
        seen.add(day)
        frequencies.add(frequency)
        raw = selected[0].get('valor')
        if raw in (None, '', ':', '..', '...'): raw = None
        result.append((day, raw))
    if not result or len(frequencies) != 1:
        raise ValueError('No INE series or mixed frequencies')
    title = data.get('IndicadorDsg') or meta.get('IndicadorDsg') or code
    title = ' · '.join([title, *[f'{k}={v}' for k, v in sorted(dimensions.items())]])
    return title, {'metadata': meta, 'selection': dimensions}, result, next(iter(frequencies))


def identifier(code, dimensions):
    import json
    return code + ':' + json.dumps(dimensions, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
