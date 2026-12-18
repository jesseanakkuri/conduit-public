"""Selected Statistics Norway figures from the official release page.

The release table carries only its most recent quarterly observations; refresh
accumulates those observations in the registry as new releases arrive.
"""
import json
import re
from datetime import date
from html.parser import HTMLParser

import requests

URL = ('https://www.ssb.no/en/nasjonalregnskap-og-konjunkturer/nasjonalregnskap/'
       'statistikk/nasjonalregnskap-inntekts-og-kapitalregnskapet')
SERIES = {'gross_national_income': {'title': 'Gross national income, current prices, seasonally adjusted',
                                    'concept': 'gross national income'}}


class _Figures(HTMLParser):
    def __init__(self):
        super().__init__(); self.inside = False; self.parts = []; self.payloads = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'script' and a.get('data-react4xp-ref') == 'figures' and a.get('type') == 'application/json':
            self.inside = True; self.parts = []
    def handle_data(self, data):
        if self.inside: self.parts.append(data)
    def handle_endtag(self, tag):
        if tag == 'script' and self.inside:
            self.payloads.append(json.loads(''.join(self.parts))); self.inside = False


def _get(url):
    r = requests.get(url, timeout=60); r.raise_for_status(); return r


def get_series(release_series):
    if release_series not in SERIES: raise ValueError('Unknown SSB release series')
    parser = _Figures(); parser.feed(_get(URL).text)
    tables = []
    for p in parser.payloads:
        for figure in p.get('props', {}).get('accordions', []):
            table = figure.get('props', {}).get('table', {})
            caption = table.get('caption', {}).get('content', '')
            if caption == 'Production and income for Norway. Main aggregates. NOK million': tables.append(table)
    if len(tables) != 1: raise ValueError('SSB national-income table not uniquely identified')
    table = tables[0]
    try:
        headers = table['thead'][0]['tr'][0]['th']
        candidates = [r['td'] for block in table['tbody'] for r in block['tr'] if r.get('th') == ['= GROSS NATIONAL INCOME']]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError('SSB table structure changed') from exc
    if len(candidates) != 1 or len(candidates[0]) != len(headers):
        raise ValueError('SSB national-income row changed')
    observations = []
    for label, value in zip(headers, candidates[0], strict=True):
        m = re.fullmatch(r'([1-4])(?:st|nd|rd|th) quarter (\d{4})', str(label))
        if not m: continue
        raw = str(value).replace(' ', '').replace('\xa0', '')
        if not re.fullmatch(r'-?\d+(?:\.\d+)?', raw): raise ValueError('Unexpected SSB national-income value')
        observations.append((date(int(m[2]), 3 * (int(m[1]) - 1) + 1, 1).isoformat(), raw))
    if not observations or len({d for d, _ in observations}) != len(observations):
        raise ValueError('Missing or duplicate SSB release quarters')
    return SERIES[release_series], observations, {'release': URL, 'table': table['caption']['content'],
                                                   'row': '= GROSS NATIONAL INCOME',
                                                   'coverage': 'Latest quarterly observations only'}
