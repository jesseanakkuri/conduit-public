"""Selected quarterly figures from INSEE's national-accounts workbook."""
import io
import re
from datetime import date

import openpyxl
import requests

URL = 'https://www.insee.fr/fr/statistiques/fichier/2830166/reve-niv-vie-pouv-achat-trim.xlsx'
RELEASE = 'https://www.insee.fr/fr/statistiques/2830166'
SERIES = {'household_saving_rate': {'title': "Taux d'épargne des ménages, données trimestrielles CVS-CJO",
                                    'concept': 'household saving rate'}}


def _get(url):
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response.content


def get_series(release_series):
    if release_series not in SERIES:
        raise ValueError('Unknown INSEE release series')
    workbook = openpyxl.load_workbook(io.BytesIO(_get(URL)), read_only=True, data_only=True)
    try:
        if 'Données' not in workbook.sheetnames:
            raise ValueError('INSEE workbook sheet changed')
        rows = list(workbook['Données'].iter_rows(values_only=True))
    finally:
        workbook.close()
    if len(rows) < 5 or rows[2][0] != 'Trimestre' or rows[3][5] != "Taux d'épargne":
        raise ValueError('INSEE workbook headings changed')
    if str(rows[2][5]).replace('\xa0', ' ').strip() != 'niveau en %':
        raise ValueError('INSEE saving-rate unit changed')
    observations = []
    for row in rows[4:]:
        match = re.fullmatch(r'(\d{4})-T([1-4])', str(row[0]))
        if not match:
            continue
        value = row[5]
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError('Unexpected INSEE saving-rate value')
        observations.append((date(int(match[1]), 3 * (int(match[2]) - 1) + 1, 1).isoformat(), value))
    if not observations or len({d for d, _ in observations}) != len(observations):
        raise ValueError('Missing or duplicate INSEE release quarters')
    return SERIES[release_series], observations, {'release': RELEASE, 'workbook': URL,
        'sheet': 'Données', 'column': "Taux d'épargne", 'unit': 'percent',
        'adjustment': 'seasonally adjusted and working-day adjusted'}
