"""Selected Stats NZ headline indicators from official release files and charts."""

import csv
import html
import io
import json
import re
from datetime import date
from urllib.parse import urljoin, urlparse

import requests

from config.url_path import STATS_NZ_CATALOG_URL as CATALOG
from config.url_path import STATS_NZ_UNEMPLOYMENT_URL as UNEMPLOYMENT

HEADLINES = {
    'unemployment_rate': {'title': 'Unemployment rate, total, seasonally adjusted', 'source': UNEMPLOYMENT,
                          'concept': 'unemployment rate', 'unit': 'percent', 'seasonal_adjustment': 'seasonally_adjusted', 'measure_type': 'rate'},
    'cpi': {'title': 'Consumers price index, all groups, New Zealand', 'source': CATALOG,
            'series_reference': 'CPIQ.SE9A', 'prefix': 'consumers-price-index-', 'suffix': '-quarter-index-numbers.csv',
            'concept': 'consumer price index', 'unit': None, 'seasonal_adjustment': 'not_seasonally_adjusted', 'measure_type': 'index'},
    'gdp': {'title': 'Gross domestic product - production measure, chain volume, seasonally adjusted', 'source': CATALOG,
            'series_reference': 'SNEQ.SG01RSC00B01', 'prefix': 'gross-domestic-product-', 'suffix': '-quarter.csv',
            'concept': 'gross domestic product', 'unit': 'NZD', 'seasonal_adjustment': 'seasonally_adjusted', 'measure_type': 'level', 'scalar_unit': 1000000, 'price_basis': 'real', 'stock_flow': 'flow'},
}

# The GDP release contains the official expenditure components as well as the
# production headline.  Keep each identity and its complete provider signature
# explicit so a changed release cannot silently select a different series.
_GDP_EXPENDITURE = {
    'private_consumption_deflator': ('SNEQ.SG08NSC01P30T1', 'Private final consumption expenditure implicit price deflator', 'private consumption deflator', 'not_applicable', 'Series, Implicit price deflator, Seasonally adjusted, Sector of ownership', 'Final Consumption Expenditure', 'Total Market and Non-Market', 'Private'),
    'compensation_nominal': ('SNEQ.SG03SD01R000S900', 'Compensation of employees, current prices', 'compensation of employees', 'nominal', 'GDP(I), current prices', 'Seasonally Adjusted', 'Compensation of employees receivable', 'Total'),
    'gdp_nominal': ('SNEQ.SG02NSC00B15', 'Gross Domestic Product - expenditure measure', 'gross domestic product', 'nominal', 'Series, GDP(E), Nominal, Seasonally adjusted, Total', 'Gross Domestic Product - expenditure measure', '', ''),
    'private_consumption_real': ('SNEQ.SG02RSC30P30G', 'Private consumption including NPISH, chain volume', 'private consumption', 'real', 'Series, GDP(E), Chain volume, SA, Institutional sector, FCE', 'Final Consumption Expenditure', 'Private Non Profit Organisations and Households Combined', ''),
    'government_consumption_real': ('SNEQ.SG02RSC30P30C', 'Government consumption, chain volume', 'government consumption', 'real', 'Series, GDP(E), Chain volume, SA, Institutional sector, FCE', 'Final Consumption Expenditure', 'General Government', ''),
    'fixed_capital_real': ('SNEQ.SG02RSC01P51T4', 'Gross fixed capital formation, all sectors, chain volume', 'gross fixed capital formation', 'real', 'Series, GDP(E), Chain volume, Seasonally adjusted, Sector of ownership', 'Gross Fixed Capital Formation', 'Total Market and Non-Market', 'All Sectors'),
    'inventories_real': ('SNEQ.SG02RSC00P52', 'Changes in inventories, chain volume', 'change in inventories', 'real', 'Series, GDP(E), Chain volume, Seasonally adjusted, Total', 'Changes in Inventories', '', ''),
    'residential_investment_real': ('SNEQ.SG02RSC11P51AN1110', 'Residential buildings investment, chain volume', 'residential fixed investment', 'real', 'Series, GDP(E), Chain volume, Seasonally adjusted, Asset type', 'Gross Fixed Capital Formation', 'Residential buildings', ''),
    'nonresidential_investment_real': ('SNEQ.SG02RSC11P51AN1199', 'Fixed assets other than residential buildings, chain volume', 'nonresidential fixed investment', 'real', 'Series, GDP(E), Chain volume, Seasonally adjusted, Asset type', 'Gross Fixed Capital Formation', 'Fixed Assets other than Residential Buildings', ''),
    'machinery_investment_real': ('SNEQ.SG02RSC11P51AN1140', 'Plant machinery and equipment investment, chain volume', 'machinery and equipment investment', 'real', 'Series, GDP(E), Chain volume, Seasonally adjusted, Asset type', 'Gross Fixed Capital Formation', 'Plant machinery and equipment', ''),
    'intangible_investment_real': ('SNEQ.SG02RSC11P51AN1170', 'Intangible fixed assets investment, chain volume', 'intellectual property investment', 'real', 'Series, GDP(E), Chain volume, Seasonally adjusted, Asset type', 'Gross Fixed Capital Formation', 'Intangible Fixed Assets', ''),
    'exports_real': ('SNEQ.SG06RSC00P60', 'Exports of goods and services, chain volume', 'exports of goods and services', 'real', 'Series, External account, Chain volume, Seasonally adjusted, Total', 'Exports of Goods and Services', '', ''),
    'imports_real': ('SNEQ.SG06RSC00P70', 'Imports of goods and services, chain volume', 'imports of goods and services', 'real', 'Series, External account, Chain volume, Seasonally adjusted, Total', 'Imports of Goods and Services', '', ''),
    'national_income_real': ('SNEQ.SG04RSC00B05', 'Gross national income, chain volume', 'gross national income', 'real', 'Series, National disposable income account, Chain volume, SA, Total', 'National Income - gross', '', ''),
    'gdp_deflator': ('SNEQ.SG08NSC00B15', 'GDP expenditure measure implicit price deflator', 'GDP deflator', 'not_applicable', 'Series, Implicit price deflator, Seasonally adjusted, Total', 'Gross Domestic Product - expenditure measure', '', ''),
}
for key, (reference, title, concept, basis, group, title1, title2, title3) in _GDP_EXPENDITURE.items():
    index = key.endswith('_deflator')
    HEADLINES[key] = {
        'title': title + ', seasonally adjusted', 'source': CATALOG,
        'series_reference': reference, 'prefix': 'gross-domestic-product-', 'suffix': '-quarter.csv',
        'concept': concept, 'unit': 'index' if index else 'NZD',
        'scalar_unit': 1 if index else 1000000, 'seasonal_adjustment': 'seasonally_adjusted',
        'price_basis': basis, 'stock_flow': 'not_applicable' if index else 'flow',
        'measure_type': 'index' if index else 'level',
        'expected_fields': {'Group': group, 'Series_title_1': title1, 'Series_title_2': title2,
                            'Series_title_3': title3, 'UNITS': 'Index' if index else 'Dollars',
                            'MAGNITUDE': '0' if index else '6'},
    }

for key, reference, concept, description in (
    ('core_cpi', 'CPIQ.SE9NS1450', 'core consumer price index', 'All groups less food group, household energy subgroup, and'),
    ('goods_cpi', 'CPIQ.SE9NS1130', 'goods consumer price index', 'All groups – goods component'),
    ('services_cpi', 'CPIQ.SE9NS1140', 'services consumer price index', 'All groups – services component'),
    ('energy_cpi', 'CPIQ.SE9NS3300', 'energy consumer price index', 'Household energy subgroup and vehicle fuels'),
):
    HEADLINES[key] = {
        **HEADLINES['cpi'], 'concept': concept, 'unit': 'index', 'series_reference': reference,
        'title': 'CPI, ' + (description + ' vehicle fuels' if key == 'core_cpi' else description),
        'suffix': '-quarter-infoshare-data.csv', 'infoshare_description': description,
    }

HEADLINES['food_cpi'] = {
    **HEADLINES['cpi'], 'series_reference': 'CPIQ.SE901', 'title': 'CPI, Food, New Zealand',
    'concept': 'food consumer price index', 'unit': 'index',
    'expected_fields': {'Group': 'CPI Level 1 Groups for New Zealand', 'Series_title_1': 'Food', 'UNITS': 'Index'},
}

for direction, reference in [('Import', 'OTPQ.SIA1I91'), ('Export', 'OTPQ.SEA1E91')]:
    HEADLINES[direction.lower() + '_prices'] = {
        **HEADLINES['cpi'], 'series_reference': reference, 'unit': 'index',
        'title': direction + ' price index, all merchandise, June 2002 quarter = 1000',
        'concept': direction.lower() + ' price index', 'prefix': 'overseas-trade-indexes-',
        'suffix': '-quarter-provisional.csv',
        'expected_fields': {'Group': direction + ' price indexes - analytical', 'UNITS': 'Index',
                            'Series_title_1': 'Price', 'Series_title_2': 'All merchandise',
                            'Series_title_3': 'June 2002 Quarter Base (=1000)'},
    }

for key, reference, title, concept, transaction, sector, sector_name in (
    ('household_disposable_income', 'SNEQ.SG04SB06G000S500', 'Household gross disposable income', 'household disposable income', 'B06G', '5', 'Households'),
    ('corporate_operating_surplus', 'SNEQ.SG04SB021G00S100', 'Non-financial business gross operating surplus', 'gross operating surplus', 'B021G', '1', 'Non-financial business enterprises'),
):
    HEADLINES[key] = {
        'title': title + ', experimental, seasonally adjusted', 'source': CATALOG,
        'series_reference': reference, 'prefix': 'na-isal-', 'suffix': '-quarter-institutional-sector-accounts.csv',
        'concept': concept, 'unit': 'NZD', 'scalar_unit': 1000000, 'seasonal_adjustment': 'seasonally_adjusted',
        'price_basis': 'nominal', 'stock_flow': 'flow', 'measure_type': 'level', 'sector_csv': True,
        'expected_fields': {'Transaction': transaction, 'Transaction_Label': 'Gross operating surplus' if key == 'corporate_operating_surplus' else 'Gross disposable income',
                            'Sector': sector, 'Sector_name': sector_name, 'seasonality': 'S', 'Units': 'Dollars',
                            'Magnitude': '6', 'SNA_Account': 'Income and Outlay'},
    }
MONTHS = {'march': 3, 'june': 6, 'september': 9, 'december': 12}


def _get(url):
    response = requests.get(url, timeout=90)
    response.raise_for_status()
    return response


def _period(value):
    match = re.fullmatch(r'(\d{4})\.(03|06|09|12)', value)
    if not match:
        raise ValueError(f'Unsupported Stats NZ quarterly period: {value!r}')
    return date(int(match[1]), int(match[2]) - 2, 1).isoformat()


def _release_url(spec):
    text = html.unescape(_get(CATALOG).text).replace('\\/', '/')
    pairs = re.findall(r'"Name":"([^"\\]+)"[^{}]*?"DocumentLink":"([^"\\]+)', text)
    choices = []
    for name, path in pairs:
        if not name.startswith(spec['prefix']) or not name.endswith(spec['suffix']):
            continue
        middle = name[len(spec['prefix']):-len(spec['suffix'])]
        match = re.fullmatch(r'(march|june|september|december)-(\d{4})', middle)
        if match:
            url = urljoin(CATALOG, path)
            if urlparse(url).scheme == 'https' and urlparse(url).netloc == 'www.stats.govt.nz':
                choices.append(((int(match[2]), MONTHS[match[1]]), url))
    if not choices:
        raise ValueError('Stats NZ release file not found in catalogue')
    return max(choices)[1]


def _csv_series(spec):
    url = _release_url(spec)
    content = _get(url).content
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        if 'infoshare_description' not in spec:
            raise
        text = content.decode('cp1252')
    reader = csv.DictReader(io.StringIO(text))
    if 'infoshare_description' in spec:
        expected = {'Series_Reference', 'Period', 'Data_Value', 'Type', 'Description'}
        if not expected <= set(reader.fieldnames or []):
            raise ValueError('Unexpected Stats NZ Infoshare columns')
        rows = [row for row in reader if row['Series_Reference'] == spec['series_reference']]
        if not rows or any(row['Type'] != 'Non-standard series' or
                           not row['Description'].startswith(spec['infoshare_description']) for row in rows):
            raise ValueError('Stats NZ Infoshare series missing or description changed')
        observations = [(_period(row['Period']), None if row['Data_Value'] in ('', 'NA')
                         else row['Data_Value']) for row in rows]
        return observations, {'catalogue': CATALOG, 'file': url, 'series_reference': spec['series_reference'],
                              'provider_fields': {k: rows[0][k] for k in ('Type', 'Description', 'Group')}}
    expected = {'Series_reference', 'Period', 'Data_value', 'UNITS', 'Group', 'Series_title_1'}
    if not reader.fieldnames or not expected <= set(reader.fieldnames):
        raise ValueError('Unexpected Stats NZ release CSV columns')
    rows = [row for row in reader if row['Series_reference'] == spec['series_reference']]
    if not rows:
        raise ValueError('Stats NZ release does not contain the selected series')
    first = rows[0]
    expected = spec.get('expected_fields')
    signature = ('CPI All Groups for New Zealand', 'All groups', 'Index') if spec['series_reference'] == 'CPIQ.SE9A' else ('Series, GDP(P), Chain volume, Seasonally adjusted, Total', 'Gross Domestic Product - production measure', 'Dollars')
    if expected and any(any(r.get(k) != v for k, v in expected.items()) for r in rows):
        raise ValueError('Stats NZ series description changed; review before importing')
    if not expected and any((r['Group'], r['Series_title_1'], r['UNITS']) != signature for r in rows):
        raise ValueError('Stats NZ series description changed; review before importing')
    if not expected and spec['series_reference'].startswith('SNEQ.') and any(r.get('MAGNITUDE') != '6' for r in rows):
        raise ValueError('Stats NZ GDP scale changed; review before importing')
    observations = [(_period(r['Period']), None if r['Data_value'].strip().upper() in ('NA', '') else r['Data_value']) for r in rows]
    return observations, {'catalogue': CATALOG, 'file': url, 'series_reference': spec['series_reference'],
                          'provider_fields': {k: v for k, v in first.items() if k not in ('Period', 'Data_value', 'STATUS')}}


def _sector_series(spec):
    url = _release_url(spec)
    reader = csv.DictReader(io.StringIO(_get(url).content.decode('utf-8-sig')))
    required = {'Series_reference', 'period', 'value', 'Status', *spec['expected_fields']}
    if not reader.fieldnames or not required <= set(reader.fieldnames):
        raise ValueError('Unexpected Stats NZ sector-account CSV columns')
    rows = [row for row in reader if row['Series_reference'] == spec['series_reference']]
    if not rows or any(any(row.get(k) != v for k, v in spec['expected_fields'].items()) for row in rows):
        raise ValueError('Stats NZ sector series description changed; review before importing')
    observations = [(_period(row['period']), None if row['value'].strip().upper() in ('NA', '') else row['value']) for row in rows]
    return observations, {'catalogue': CATALOG, 'file': url, 'series_reference': spec['series_reference'],
                          'provider_fields': {k: rows[0][k] for k in required if k not in ('period', 'value')}}


def _unemployment():
    text = html.unescape(_get(UNEMPLOYMENT).text)
    pattern = r'"Title":"((?:[^"\\]|\\.)*)","ClassName":"SeriesGroup","Type":"line","GraphCsvData":"((?:[^"\\]|\\.)*)"'
    candidates = []
    for match in re.finditer(pattern, text):
        title, data = (json.loads('"' + value + '"') for value in match.groups())
        if not title.lower().startswith('unemployment rate by sex, seasonally adjusted'):
            continue
        rows = list(csv.reader(io.StringIO(data)))
        if not rows or rows[0][0] != 'Quarter':
            continue
        total = [r for r in rows[1:] if r and r[0] == 'Total']
        if len(total) != 1 or len(total[0]) != len(rows[0]):
            raise ValueError('Unexpected Stats NZ unemployment chart')
        observations = []
        for label, value in zip(rows[0][1:], total[0][1:], strict=True):
            m = re.fullmatch(r'(Mar|Jun|Sept|Dec)-(\d{2})', label)
            if not m:
                raise ValueError('Unexpected unemployment quarter label')
            year = 2000 + int(m[2])
            month = {'Mar': 1, 'Jun': 4, 'Sept': 7, 'Dec': 10}[m[1]]
            observations.append((date(year, month, 1).isoformat(), value))
        if observations:
            candidates.append((observations[-1][0], title, observations))
    if not candidates:
        raise ValueError('Stats NZ unemployment chart not found')
    _, title, observations = max(candidates, key=lambda item: item[0])
    return observations, {'page': UNEMPLOYMENT, 'chart_title': title, 'selection': 'Total'}


def get_series(headline_series):
    if headline_series not in HEADLINES:
        raise ValueError('Unknown Stats NZ headline series')
    spec = HEADLINES[headline_series]
    observations, evidence = (_unemployment() if headline_series == 'unemployment_rate' else
                              _sector_series(spec) if spec.get('sector_csv') else _csv_series(spec))
    dates = [d for d, _ in observations]
    if len(dates) != len(set(dates)):
        raise ValueError('Duplicate Stats NZ period')
    return spec, observations, evidence
