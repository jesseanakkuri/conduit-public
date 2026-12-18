"""Selected Istat quarterly accounts from official press-release workbooks."""
import re
import xml.etree.ElementTree as ET
from datetime import date
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import requests
import xlrd
import openpyxl
import io
from .japan_cabinet import _Links

FEED = 'https://www.istat.it/en/tag/quarterly-accounts/feed/'
_ITEMS = {
    'gdp_real': ('chained', 2, 2, 'GDP', 'gross domestic product', 'real'),
    'private_consumption_real': ('chained', 5, 3, 'Households and NPISH consumption', 'private consumption', 'real'),
    'government_consumption_real': ('chained', 6, 3, 'Government consumption', 'government consumption', 'real'),
    'fixed_capital_real': ('chained', 7, 3, 'Total', 'gross fixed capital formation', 'real'),
    'imports_real': ('chained', 3, 2, 'Imports of goods and services', 'imports of goods and services', 'real'),
    'exports_real': ('chained', 15, 2, 'Exports of goods and services', 'exports of goods and services', 'real'),
    'residential_real': ('chained', 8, 3, 'Dwellings', 'residential fixed investment', 'real'),
    'machinery_real': ('chained', 10, 3, 'Machinery and equipment and weapon systems', 'machinery and equipment investment', 'real'),
    'intellectual_property_real': ('chained', 13, 3, 'Intellectual property products', 'intellectual property investment', 'real'),
    'gdp_deflator': ('deflator', 2, 2, 'GDP', 'GDP deflator', 'not_applicable'),
}
SERIES = {k: {'title': v[3] + ', seasonally and calendar adjusted', 'concept': v[4], 'basis': v[5]}
          for k, v in _ITEMS.items()}
_SECTOR = {
    'household_disposable_income': ('Table 1.1', 2, 'Gross disposable income', 'household disposable income', 'nominal', 'level'),
    'household_saving_rate': ('Table 1.1', 7, 'Gross saving rate (b)', 'household saving rate', 'not_applicable', 'rate'),
    'corporate_operating_surplus': ('Table 2.1', 3, 'Gross operating surplus', 'gross operating surplus', 'nominal', 'level'),
}
SERIES.update({k: {'title': v[2] + ', seasonally adjusted', 'concept': v[3], 'basis': v[4], 'kind': v[5]}
               for k, v in _SECTOR.items()})
SECTOR_FEED = 'https://www.istat.it/en/tag/gg-accounts-income-savings-and-profits/feed/'
ANNUAL_RELEASE = 'https://www.istat.it/comunicato-stampa/conti-economici-nazionali-anni-2010-2025/'
SERIES['annual_compensation'] = {'title': 'Compensation of employees, total economy, annual',
                                  'concept': 'compensation of employees', 'basis': 'nominal', 'frequency': 'annual'}


def _get(url):
    r = requests.get(url, timeout=60); r.raise_for_status(); return r


def _latest_release():
    root = ET.fromstring(_get(FEED).content)
    for item in root.findall('./channel/item'):
        title = item.findtext('title', '')
        if re.search(r'quarterly\s+national accounts', title, re.I):
            url = item.findtext('link', '')
            if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.istat.it':
                raise ValueError('Unexpected Istat release host')
            return url, parsedate_to_datetime(item.findtext('pubDate')).year
    raise ValueError('Latest Istat quarterly national accounts release not found')


def get_series(release_series):
    if release_series == 'annual_compensation': return _annual_compensation()
    if release_series in _SECTOR: return _sector_series(release_series)
    if release_series not in _ITEMS: raise ValueError('Unknown Istat release series')
    sheet_name, column, header_row, label, _, basis = _ITEMS[release_series]
    release, release_year = _latest_release()
    p = _Links(); p.feed(_get(release).text)
    links = {urljoin(release, href) for href, text in p.links
             if text.strip().casefold() == 'table gdp and expenditure components'}
    if len(links) != 1: raise ValueError('Latest Istat release has no uniquely identified GDP workbook')
    url = links.pop()
    if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.istat.it' or not url.lower().endswith('.xls'):
        raise ValueError('Unexpected Istat workbook URL')
    book = xlrd.open_workbook(file_contents=_get(url).content)
    sheet = book.sheet_by_name(sheet_name)
    normalize = lambda x: ' '.join(str(x).split())
    if normalize(sheet.cell_value(header_row, column)) != label:
        raise ValueError('Istat GDP workbook heading changed; review required')
    if 'seasonally and calendar adjusted' not in ' '.join(normalize(x).lower() for x in sheet.row_values(1)):
        raise ValueError('Istat seasonal adjustment changed; review required')
    summary = ' '.join(normalize(x) for row in (sheet.row_values(0), sheet.row_values(1)) for x in row)
    match = re.search(r'reference year\s*(\d{4})', summary, re.I)
    if not match or (basis == 'real' and 'millions of euro' not in summary.lower()):
        raise ValueError('Istat unit or reference year changed; review required')
    if match[1] != '2020':
        raise ValueError('Istat reference year changed; update registered metadata before refreshing')
    observations = []; current_year = None
    for row_no in range(4, sheet.nrows):
        row = sheet.row_values(row_no); label_cell = str(row[0]).strip()
        if label_cell.casefold().startswith('percentage changes'): break
        m = re.fullmatch(r'(?:(\d{2}|\d{4})\s+)?(I|II|III|IV)', label_cell)
        if not m: continue
        if m[1]:
            y = int(m[1]); current_year = y if y > 99 else (release_year // 100) * 100 + y
            if current_year > release_year: current_year -= 100
        if current_year is None: raise ValueError('Istat quarter lacks an associated year')
        quarter = {'I': 1, 'II': 2, 'III': 3, 'IV': 4}[m[2]]
        value = row[column]
        if not isinstance(value, (int, float)): raise ValueError('Unexpected Istat observation value')
        observations.append((date(current_year, 3 * (quarter - 1) + 1, 1).isoformat(), value))
    if not observations or len({x[0] for x in observations}) != len(observations):
        raise ValueError('Missing or duplicate Istat quarterly observations')
    return SERIES[release_series], observations, {'feed': FEED, 'release': release, 'file': url,
        'sheet': sheet_name, 'column': column, 'heading': label, 'reference_period': match[1]}


def _sector_series(key):
    sheet_name, column, heading, _, _, kind = _SECTOR[key]
    root = ET.fromstring(_get(SECTOR_FEED).content)
    item = next((x for x in root.findall('./channel/item') if 'quarterly non-financial sector accounts' in x.findtext('title', '').casefold()), None)
    if item is None: raise ValueError('Latest Istat quarterly sector accounts release not found')
    release = item.findtext('link', '')
    if urlparse(release).scheme != 'https' or urlparse(release).netloc != 'www.istat.it':
        raise ValueError('Unexpected Istat sector release host')
    p = _Links(); p.feed(_get(release).text)
    links = {urljoin(release, href) for href, text in p.links if text.strip().casefold() == 'tables' and href.lower().endswith('.xlsx')}
    if len(links) != 1: raise ValueError('Istat sector workbook not uniquely identified')
    url = links.pop()
    if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.istat.it':
        raise ValueError('Unexpected Istat sector workbook host')
    book = openpyxl.load_workbook(io.BytesIO(_get(url).content), read_only=True, data_only=True)
    try:
        sheet = book[sheet_name]
        if sheet.cell(4, column + 1).value != heading or 'Seasonally adjusted data' not in str(sheet.cell(3, 3).value):
            raise ValueError('Istat sector series heading or adjustment changed')
        if kind == 'rate' and sheet.cell(3, column + 1).value != 'Percentage values':
            raise ValueError('Istat saving-rate unit changed')
        if kind == 'level' and 'Millions of euro' not in str(sheet.cell(3, 3).value):
            raise ValueError('Istat sector currency scale changed')
        year = None; observations = []
        for row in sheet.iter_rows(min_row=6, values_only=True):
            if len(row) <= column or not re.fullmatch(r'Q[1-4]', str(row[1])): continue
            if isinstance(row[0], int): year = row[0]
            if year is None or not isinstance(row[column], (int, float)): raise ValueError('Unexpected Istat sector observation')
            observations.append((date(year, 3 * (int(row[1][1]) - 1) + 1, 1).isoformat(), row[column]))
        if not observations or len({x[0] for x in observations}) != len(observations):
            raise ValueError('Missing or duplicate Istat sector quarters')
        return SERIES[key], observations, {'feed': SECTOR_FEED, 'release': release, 'file': url,
                                          'sheet': sheet_name, 'column': column, 'heading': heading}
    finally:
        book.close()


def _annual_compensation():
    parser = _Links(); parser.feed(_get(ANNUAL_RELEASE).text)
    links = {urljoin(ANNUAL_RELEASE, href) for href, text in parser.links
             if text.strip().casefold() == 'tavole' and href.lower().endswith('.xls')}
    if len(links) != 1: raise ValueError('Istat annual accounts workbook not uniquely identified')
    url = links.pop()
    if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.istat.it':
        raise ValueError('Unexpected Istat annual workbook host')
    book = xlrd.open_workbook(file_contents=_get(url).content)
    sheet = book.sheet_by_name('Tavv. 14-17')
    if 'Redditi da lavoro dipendente' not in sheet.cell_value(0, 0) or 'milioni di euro' not in sheet.cell_value(0, 0):
        raise ValueError('Istat annual compensation title or unit changed')
    headings = sheet.row_values(3)
    candidates = [sheet.row_values(i) for i in range(4, min(sheet.nrows, 21)) if sheet.cell_value(i, 0) == 'Totale']
    if len(candidates) != 1: raise ValueError('Istat annual total compensation row not unique')
    observations = []
    for year, value in zip(headings[1:], candidates[0][1:], strict=True):
        match = re.match(r'^(\d{4})(?:\s|$)', str(year)) if isinstance(year, str) else None
        parsed_year = int(year) if isinstance(year, (float, int)) and int(year) == year else (int(match[1]) if match else None)
        if parsed_year is None or not isinstance(value, (float, int)):
            raise ValueError('Unexpected Istat annual compensation observation')
        observations.append((date(parsed_year, 1, 1).isoformat(), value))
    if not observations or len({d for d, _ in observations}) != len(observations):
        raise ValueError('Missing or duplicate Istat annual observations')
    return SERIES['annual_compensation'], observations, {'release': ANNUAL_RELEASE, 'file': url,
        'sheet': 'Tavv. 14-17', 'table': 'Tavola 14', 'row': 'Totale',
        'coverage': 'Fixed 2021–2025 release; later releases require a new source selection'}
