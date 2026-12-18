import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.connection import abs_release
from src.connection.series import download


class AbsReleaseTests(unittest.TestCase):
    def test_series_and_quarter_conversion(self):
        workbook = MagicMock()
        sheet = workbook.__getitem__.return_value
        header = [('label', 'GROSS DISPOSABLE INCOME ;'), ('Unit', '$ Millions'),
                  ('Series Type', 'Seasonally Adjusted'), ('Data Type', 'DERIVED'),
                  ('Frequency', 'Quarter'), ('Collection Month', 3), ('Series Start', None),
                  ('Series End', None), ('No. Obs', 2), ('Series ID', 'A2302939L')]
        sheet.iter_rows.side_effect = [header, [(datetime(2025, 3, 1), 123), (datetime(2025, 6, 1), 456)]]
        page = '<a href="/data/5206020_Household_Income.xlsx">workbook</a>'
        with patch.object(abs_release, '_get', side_effect=[SimpleNamespace(text=page), SimpleNamespace(content=b'xlsx')]), \
             patch.object(abs_release.openpyxl, 'load_workbook', return_value=workbook):
            result = download('abs', release_series='household_disposable_income')
        self.assertEqual(result['observations'], [{'date': '2025-01-01', 'value': 123.0},
                                                   {'date': '2025-04-01', 'value': 456.0}])
        workbook.close.assert_called_once()

    def test_rejects_changed_unit(self):
        workbook = MagicMock(); sheet = workbook.__getitem__.return_value
        header = [('label', 'GROSS DISPOSABLE INCOME ;'), ('Unit', 'Thousands'),
                  ('Series Type', 'Seasonally Adjusted'), ('Data Type', 'DERIVED'),
                  ('Frequency', 'Quarter'), ('Collection Month', 3), ('Series Start', None),
                  ('Series End', None), ('No. Obs', 1), ('Series ID', 'A2302939L')]
        sheet.iter_rows.return_value = header
        page = '<a href="/data/5206020_Household_Income.xlsx">workbook</a>'
        with patch.object(abs_release, '_get', side_effect=[SimpleNamespace(text=page), SimpleNamespace(content=b'xlsx')]), \
             patch.object(abs_release.openpyxl, 'load_workbook', return_value=workbook):
            with self.assertRaisesRegex(ValueError, 'unit or frequency changed'):
                abs_release.get_series('household_disposable_income')


if __name__ == '__main__': unittest.main()
