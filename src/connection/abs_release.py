"""Selected ABS national-account series from the official release workbook."""
import io
from datetime import date, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import openpyxl
import requests

RELEASE = 'https://www.abs.gov.au/statistics/economy/national-accounts/australian-national-accounts-national-income-expenditure-and-product/latest-release'
SERIES = {'household_disposable_income': {'id': 'A2302939L', 'title': 'Gross disposable income, households, seasonally adjusted',
                                         'concept': 'household disposable income'}}


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(); self.hrefs = []
    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            href = dict(attrs).get('href')
            if href: self.hrefs.append(href)


def _get(url):
    r = requests.get(url, timeout=60); r.raise_for_status(); return r


def get_series(release_series):
    if release_series not in SERIES: raise ValueError('Unknown ABS release series')
    spec = SERIES[release_series]
    p = _Links(); p.feed(_get(RELEASE).text)
    candidates = {urljoin(RELEASE, h) for h in p.hrefs if h.endswith('/5206020_Household_Income.xlsx')}
    if len(candidates) != 1: raise ValueError('ABS household income workbook not uniquely identified')
    url = candidates.pop()
    if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.abs.gov.au':
        raise ValueError('Unexpected ABS workbook host')
    book = openpyxl.load_workbook(io.BytesIO(_get(url).content), read_only=True, data_only=True)
    try:
        sheet = book['Data1']; header = list(sheet.iter_rows(min_row=1, max_row=10, values_only=True))
        ids = [i for i, value in enumerate(header[9]) if value == spec['id']]
        if len(ids) != 1: raise ValueError('ABS series identifier not found uniquely')
        col = ids[0]
        if (header[0][col], header[1][col], header[2][col], header[4][col]) != (
            'GROSS DISPOSABLE INCOME ;', '$ Millions', 'Seasonally Adjusted', 'Quarter'):
            raise ValueError('ABS series definition, unit or frequency changed; review required')
        observations = []
        for row in sheet.iter_rows(min_row=11, values_only=True):
            period = row[0]
            if not isinstance(period, (date, datetime)): continue
            if period.month not in (3, 6, 9, 12): raise ValueError('Unexpected ABS quarter label')
            value = row[col]
            if value is not None and not isinstance(value, (float, int)):
                raise ValueError('Unexpected ABS observation value')
            observations.append((date(period.year, period.month - 2, 1).isoformat(), value))
        if not observations or len({d for d, _ in observations}) != len(observations):
            raise ValueError('Missing or duplicate ABS quarters')
        return spec, observations, {'release': RELEASE, 'file': url, 'series_id': spec['id'],
                                     'unit': '$ Millions', 'series_type': 'Seasonally Adjusted'}
    finally:
        book.close()
