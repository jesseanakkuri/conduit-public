import io
import unittest
from unittest.mock import patch

import openpyxl
from src.connection import insee_release
from src.connection.series import download


def workbook_bytes(label="Taux d'épargne", duplicate=False):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Données'
    sheet.append(['Évolution du revenu'])
    sheet.append([])
    sheet.append(['Trimestre', None, None, None, None, 'niveau en %'])
    sheet.append([None, None, None, None, None, label])
    sheet.append(['2026¹', None, None, None, None, 'nd'])
    sheet.append(['2026-T3', None, None, None, None, 17.4])
    sheet.append(['2026-T2', None, None, None, None, 17.5])
    if duplicate:
        sheet.append(['2026-T2', None, None, None, None, 17.5])
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


class InseeReleaseTests(unittest.TestCase):
    def test_only_quarterly_saving_rate_is_returned(self):
        with patch.object(insee_release, '_get', return_value=workbook_bytes()):
            result = download('insee_fr', release_series='household_saving_rate')
        self.assertEqual(result['observations'], [{'date': '2026-04-01', 'value': 17.5},
                                                   {'date': '2026-07-01', 'value': 17.4}])

    def test_changed_column_or_duplicate_period_fails(self):
        for data in (workbook_bytes('Other'), workbook_bytes(duplicate=True)):
            with self.subTest():
                with patch.object(insee_release, '_get', return_value=data):
                    with self.assertRaises(ValueError):
                        insee_release.get_series('household_saving_rate')


if __name__ == '__main__':
    unittest.main()
