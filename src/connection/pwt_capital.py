"""Annual Hong Kong machinery investment from Penn World Table capital detail."""
from io import BytesIO
from math import isfinite

import openpyxl
import requests

URL = 'https://dataverse.nl/api/access/datafile/554029'
KEY = 'HKG_machinery_pwt110'
CONCEPT = 'machinery and equipment investment'
TITLE = 'Hong Kong real machinery and non-transport equipment investment, derived from PWT 11.0 (2021=100)'


def parse(book):
    if book['Info']['A1'].value != 'Penn World Table, version 11.0':
        raise ValueError('Unexpected Penn World Table version')
    rows = iter(book['Data'].values)
    headers = next(rows)
    if headers[:2] != ('countrycode', 'year'):
        raise ValueError('Missing country and year identifiers')
    indices = [headers.index(k) for k in ('Ic_Mach', 'Ip_Mach')]
    inputs = {}
    for row in rows:
        if row[0] != 'HKG':
            continue
        year = row[1]
        amount, price = (row[i] for i in indices)
        if amount is None and price is None:
            continue
        if (type(year) is not int or str(year) in inputs or
                not all(isinstance(v, (int, float)) and isfinite(v) and v > 0 for v in (amount, price))):
            raise ValueError(f'Invalid HKG investment or deflator for {year}')
        inputs[str(year)] = {'Ic_Mach': amount, 'Ip_Mach': price}
    if sorted(inputs) != list(map(str, range(1960, 2024))):
        raise ValueError('Incomplete PWT 11.0 Hong Kong investment coverage')
    real = {y: v['Ic_Mach'] / v['Ip_Mach'] for y, v in inputs.items()}
    values = [(y + '-01-01', 100 * real[y] / real['2021']) for y in sorted(real)]
    return values, dict(file=URL, sheet='Data', countrycode='HKG', inputs=inputs,
                        formula='Ic_Mach / Ip_Mach, rebased to 2021 = 100',
                        source='Penn World Table 11.0, Capital detail, University of Groningen',
                        scope='Machinery and non-transport equipment. Research estimate.')


def selection(recipe):
    if recipe != KEY:
        raise ValueError('Unknown PWT capital detail recipe')
    response = requests.get(URL, timeout=90)
    response.raise_for_status()
    book = openpyxl.load_workbook(BytesIO(response.content), read_only=True, data_only=True)
    try:
        return parse(book)
    finally:
        book.close()
