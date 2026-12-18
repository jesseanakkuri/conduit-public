"""Quarterly national accounts published by Japan's Cabinet Office.

The release tables have stable headings but no permanent series IDs; verify
the selected English heading and unit on every refresh before reading a column.
"""
import csv
import io
import re
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests
import openpyxl

ROOT = 'https://www.esri.cao.go.jp/en/sna/data/sokuhou/files/'

# table number, column, header row, exact English cell, concept, basis
_ITEMS = {
    'private_consumption_deflator': (4, 2, 5, 'PrivateConsumption', 'private consumption deflator', 'not_applicable'),
    'private_consumption_real': (0, 2, 5, 'PrivateConsumption', 'private consumption', 'real'),
    'government_consumption_real': (0, 8, 5, 'GovernmentConsumption', 'government consumption', 'real'),
    'fixed_capital_real': (0, 27, 5, 'Gross Fixed CapitalFormation', 'gross fixed capital formation', 'real'),
    'exports_real': (0, 12, 6, 'Exports', 'exports of goods and services', 'real'),
    'imports_real': (0, 13, 6, 'Imports', 'imports of goods and services', 'real'),
    'inventories_real': (1, 16, 5, 'Of WhichChange inInventories', 'change in inventories', 'real'),
    'residential_investment_real': (1, 10, 6, 'ResidentialInvestment', 'residential fixed investment', 'real'),
    'nonresidential_investment_real': (0, 6, 5, 'Private Non-Resi.Investment', 'nonresidential fixed investment', 'real'),
    'machinery_investment_real': (1, 13, 6, 'OtherMachinery andEquipment etc.', 'machinery and equipment investment', 'real'),
    'intellectual_property_real': (1, 14, 6, 'IntellectualPropertyProducts', 'intellectual property investment', 'real'),
    'compensation': (2, 3, 5, 'Seasonally Adjusted Series', 'compensation of employees', 'nominal'),
}
for _key in ('private_consumption', 'government_consumption', 'fixed_capital'):
    _column = 24 if _key == 'fixed_capital' else _ITEMS[_key + '_real'][1]
    _ITEMS[_key + '_nominal'] = (3, _column, *_ITEMS[_key + '_real'][2:-1], 'nominal')
SERIES = {k: {'title': f"{v[3]}, seasonally adjusted annual rate", 'concept': v[4], 'basis': v[5]}
          for k, v in _ITEMS.items()}
SERIES['private_consumption_deflator']['title'] = 'Private consumption deflator, seasonally adjusted, 2020=100'


HOUSEHOLD_URL = 'https://www.esri.cao.go.jp/en/sna/household/household_top.html'
_HOUSEHOLD = {
    'household_disposable_income': (8, 'Nominal disposable income', 'household disposable income', 'nominal'),
    'household_saving_rate': (13, 'Saving ratio (%)', 'household saving rate', 'not_applicable'),
}
for _key, (_, _label, _concept, _basis) in _HOUSEHOLD.items():
    SERIES[_key] = {'title': _label + ', seasonally adjusted, reference series', 'concept': _concept, 'basis': _basis}


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(); self.links = []; self.href = None; self.text = []
    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.href = dict(attrs).get('href'); self.text = []
    def handle_data(self, data):
        if self.href is not None: self.text.append(data)
    def handle_endtag(self, tag):
        if tag == 'a' and self.href is not None:
            self.links.append((self.href, ''.join(self.text).strip())); self.href = None


def _get(url):
    r = requests.get(url, timeout=60); r.raise_for_status(); return r


def _links(url):
    parser = _Links(); parser.feed(_get(url).content.decode('utf-8', errors='replace'))
    return [(urljoin(url, href), text) for href, text in parser.links]


def _latest_release():
    # The archive is ordered newest first; query the previous year in January
    # when the current year's archive may not exist yet.
    for year in (date.today().year, date.today().year - 1):
        archive = f'{ROOT}{year}/toukei_{year}.html'
        try: links = _links(archive)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404: continue
            raise
        for url, label in links:
            if 'Quarterly Estimates of GDP' in label and re.search(r'/qe\d+(?:_2)?/gdemenuea\.html$', url):
                return archive, url
    raise ValueError('No Cabinet Office quarterly GDP release found in current or prior-year archive')


SURPLUS = 'annual_operating_surplus'
SERIES[SURPLUS] = dict(title='Gross operating surplus, total economy, calendar year',
                       concept='gross operating surplus', basis='nominal')
ANNUAL_URL = 'https://www.esri.cao.go.jp/en/sna/data/kakuhou/files/2024/tables/2024i11_en.xlsx'


def _annual_surplus():
    book = openpyxl.load_workbook(io.BytesIO(_get(ANNUAL_URL).content), read_only=True, data_only=True)
    try:
        rows = list(book['CY'].values)
    finally:
        book.close()
    if ([rows[i][0] for i in (0, 2, 3)] != ['1. Total Economy', 'Calendar Year', '(Billion Yen)']
            or str(rows[23][0]).strip() != '(1) Operating surplus, gross'
            or list(rows[5][1:]) != list(range(1994, 2025))):
        raise ValueError('Japan annual sector account layout changed')
    values = [(str(y) + '-01-01', float(v)) for y, v in zip(rows[5][1:], rows[23][1:], strict=True)]
    return SERIES[SURPLUS], values, dict(file=ANNUAL_URL, sheet='CY', row=24, heading=rows[23][0].strip())


def get_series(headline_series):
    if headline_series == SURPLUS:
        return _annual_surplus()
    if headline_series in _HOUSEHOLD:
        return _household_series(headline_series)
    if headline_series not in _ITEMS: raise ValueError('Unknown Cabinet Office series')
    table, column, header_row, label, _, basis = _ITEMS[headline_series]
    archive, release = _latest_release()
    links = _links(release)
    real = [u for u, t in links if re.fullmatch(r'Real, Seasonally Adjusted Series\s*\(csv:[^)]*\)', t)]
    compensation = [u for u, t in links if re.fullmatch(r'Level and Percent Change\s*\(csv:[^)]*\)', t)]
    if len(real) != 2 or len(compensation) != 1:
        raise ValueError('Cabinet Office release table links changed; review required')
    if table == 4:
        deflators = [u for u, t in links if re.search(r'/def-qk[0-9]+\.csv$', u)
                     and t.startswith('Seasonally Adjusted Series')]
        if len(deflators) != 1:
            raise ValueError('Expected one seasonally adjusted deflator table')
        url = deflators[0]
    elif table == 3:
        nominal = [u for u, t in links if re.fullmatch(r'Nominal, Seasonally Adjusted Series\s*\(csv:[^)]*\)', t)]
        if not nominal:
            raise ValueError('Missing nominal expenditure table')
        url = nominal[0]
    else:
        url = (real + compensation)[table]
    if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.esri.cao.go.jp':
        raise ValueError('Unexpected Cabinet Office file host')
    rows = list(csv.reader(io.StringIO(_get(url).content.decode('cp932'))))
    if len(rows) <= header_row or len(rows[header_row]) <= column or rows[header_row][column].strip() != label:
        raise ValueError('Cabinet Office series heading changed; review required')
    first = ','.join(rows[1])
    if table == 4:
        reference = re.search(r'Calendar Year of (\d{4}) = 100', first)
        if not reference or not first.startswith('Deflators, Seasonally Adjusted Series'):
            raise ValueError('Cabinet Office deflator table or base changed')
    else:
        if 'Billion' not in first: raise ValueError('Cabinet Office currency scale changed; review required')
        reference = re.search(r'Chained \((\d{4})\) Yen', first) if basis == 'real' else None
    if basis == 'real' and not reference: raise ValueError('Cabinet Office volume reference year not found')
    if reference and reference[1] != '2020':
        raise ValueError('Cabinet Office reference year changed; update registered metadata before refreshing')
    current_year = None; observations = []
    for row in rows[header_row + 1:]:
        if not row: continue
        m = re.fullmatch(r'\s*(?:(\d{4})\s*/)?\s*(1|4|7|10)\s*-\s*(3|6|9|12)\s*\.\s*', row[0])
        if not m: continue
        if m[1]: current_year = int(m[1])
        if current_year is None or int(m[3]) != int(m[2]) + 2 or len(row) <= column:
            raise ValueError('Unexpected Cabinet Office quarterly period')
        value = row[column].strip().replace(',', '')
        observations.append((date(current_year, int(m[2]), 1).isoformat(), value or None))
    if not observations or len({d for d, _ in observations}) != len(observations):
        raise ValueError('Missing or duplicate Cabinet Office quarters')
    return SERIES[headline_series], observations, {'archive': archive, 'release': release, 'file': url,
                                                   'column': column, 'heading': label,
                                                   'reference_period': reference[1] if reference else None}


def _household_series(key):
    column, label, _, _ = _HOUSEHOLD[key]
    candidates = [u for u, _ in _links(HOUSEHOLD_URL)
                  if re.search(r'/kakei_\d{2}q[1-4]\.xlsx$', u)]
    if len(candidates) != 1:
        raise ValueError('Cabinet Office household workbook link changed')
    url = candidates[0]
    if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.esri.cao.go.jp':
        raise ValueError('Unexpected Cabinet Office household file host')
    book = openpyxl.load_workbook(io.BytesIO(_get(url).content), read_only=True, data_only=True)
    try:
        name = '季調系列 Seasonally adjusted series'
        if name not in book.sheetnames:
            raise ValueError('Cabinet Office household worksheet changed')
        rows = list(book[name].iter_rows(values_only=True))
    finally:
        book.close()
    if (len(rows) < 9 or rows[7][column] != label or
            'Billion Yen' not in str(rows[5][11]) or
            'Seasonally Adjusted Series' not in str(rows[3][0])):
        raise ValueError('Cabinet Office household heading or scale changed')
    if not any('Time series data are annualized' in str(r[0]) for r in rows if r):
        raise ValueError('Cabinet Office household annualization note missing')
    current_year = None
    observations = []
    for row in rows[8:]:
        if not row:
            continue
        m = re.fullmatch(r'\s*(?:(\d{4})\s*/)?\s*(1|4|7|10)\s*-\s*(3|6|9|12)\s*\.\s*', str(row[0]))
        if not m:
            continue
        if m[1]:
            current_year = int(m[1])
        if current_year is None or int(m[3]) != int(m[2]) + 2 or len(row) <= column:
            raise ValueError('Unexpected Cabinet Office household period')
        value = row[column]
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError('Unexpected Cabinet Office household value')
        observations.append((date(current_year, int(m[2]), 1).isoformat(), value))
    if not observations or len({d for d, _ in observations}) != len(observations):
        raise ValueError('Missing or duplicate Cabinet Office household quarters')
    return SERIES[key], observations, {'release': HOUSEHOLD_URL, 'file': url, 'sheet': name,
        'column': label, 'reference_series': True, 'households_include': 'private unincorporated enterprises',
        'saving_ratio': 'net saving / (disposable income + adjustment for change in pension entitlements)',
        'monetary_unit': 'billion yen', 'monetary_annualization': 'annual rate'}
