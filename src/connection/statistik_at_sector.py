"""Selected Statistics Austria quarterly sector accounts from its official ODS."""
import io
import re
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests
from python_calamine import CalamineWorkbook

PAGE = ('https://www.statistik.at/statistiken/volkswirtschaft-und-oeffentliche-finanzen/'
        'volkswirtschaftliche-gesamtrechnungen/nichtfinanzielle-sektorkonten')
SERIES = {
    'corporate_operating_surplus': {'title': 'Gross operating surplus, nonfinancial corporations', 'concept': 'gross operating surplus', 'sheet': 'Nichtfinanzielle_Kapitalges', 'code': 'B.2g', 'label': 'Betriebsüberschuss, brutto'},
    'household_disposable_income': {'title': 'Gross disposable income, households and NPISH', 'concept': 'household disposable income', 'sheet': 'Haushalte', 'code': 'B.6g', 'label': 'Verfügbares Einkommen, brutto (Ausgabenkonzept)'},
    'household_saving_rate': {'title': 'Gross saving rate, households and NPISH', 'concept': 'household saving rate', 'sheet': 'Indikatoren', 'code': None, 'label': 'Sparquote, brutto5)'},
}

class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            href = dict(attrs).get('href') or ''
            if re.search(r'/nichtfinanzielle_konten_saison_und_arbeitstagsbereinigt_\d{4}Q[1-4]_\d{4}Q[1-4]\.ods$', href):
                self.links.append(urljoin(PAGE, href))

def _get(url):
    response = requests.get(url, timeout=90)
    response.raise_for_status()
    return response

def get_series(release_series):
    if release_series not in SERIES:
        raise ValueError('Unknown Statistics Austria sector series')
    spec = SERIES[release_series]
    parser = _Links()
    parser.feed(_get(PAGE).text)
    if len(parser.links) != 1:
        raise ValueError('Statistics Austria adjusted sector workbook link changed')
    url = parser.links[0]
    if urlparse(url).scheme != 'https' or urlparse(url).netloc != 'www.statistik.at':
        raise ValueError('Unexpected Statistics Austria workbook host')
    book = CalamineWorkbook.from_filelike(io.BytesIO(_get(url).content))
    try:
        if spec['sheet'] not in book.sheet_names:
            raise ValueError('Statistics Austria sector worksheet changed')
        rows = book.get_sheet_by_name(spec['sheet']).to_python(skip_empty_area=False)
    finally:
        book.close()
    if len(rows) < 4 or 'saisonbereinigt' not in str(rows[0][0]).casefold():
        raise ValueError('Statistics Austria seasonal-adjustment heading changed')
    if spec['code'] is None:
        if 'in Prozent' not in rows[0][0]:
            raise ValueError('Statistics Austria saving-rate unit changed')
        start = 1
        selected = [r for r in rows if r and r[0] == spec['label']]
        if not any('Bruttosparen in Relation zum verfügbaren Einkommen' in str(r[0]) for r in rows if r):
            raise ValueError('Statistics Austria saving-rate definition changed')
    else:
        if rows[1][2] != 'in Mio EUR':
            raise ValueError('Statistics Austria sector monetary unit changed')
        start = 3
        selected = [r for r in rows if len(r) > 2 and r[1] == spec['code'] and r[2] == spec['label']]
    if not selected or any(row != selected[0] for row in selected[1:]):
        raise ValueError('Statistics Austria sector row missing or ambiguous')
    periods, values = rows[1][start:], selected[0][start:]
    if len(periods) != len(values):
        raise ValueError('Statistics Austria period and value counts differ')
    observations = []
    for period, value in zip(periods, values, strict=True):
        m = re.fullmatch(r'(\d{4})Q([1-4])', str(period))
        if not m or not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError('Unexpected Statistics Austria period or value')
        observations.append((date(int(m[1]), 3 * (int(m[2]) - 1) + 1, 1).isoformat(), value))
    if not observations or len({d for d, _ in observations}) != len(observations):
        raise ValueError('Missing or duplicate Statistics Austria quarters')
    return spec, observations, {'release': PAGE, 'file': url, 'sheet': spec['sheet'],
        'row': spec['label'], 'code': spec['code'], 'seasonal_adjustment': 'seasonal and working-day adjusted',
        'saving_rate_definition': 'gross saving divided by gross disposable income plus increase in pension entitlements' if spec['code'] is None else None}
