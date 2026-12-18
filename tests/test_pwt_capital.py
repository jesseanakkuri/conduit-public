import unittest
from unittest.mock import patch

from openpyxl import Workbook

from src.connection import pwt_capital
from src.connection.series import discover, download, get_metadata


class CapitalDetailTests(unittest.TestCase):
    def setUp(self):
        self.book = Workbook()
        self.book.active.title = 'Info'
        self.book.active['A1'] = 'Penn World Table, version 11.0'
        sheet = self.book.create_sheet('Data')
        sheet.append(['countrycode', 'year', 'Ip_Mach', 'Ic_Mach'])
        sheet.append(['HKG', 1959, None, None])
        sheet.append(['CHN', 2021, 1, 1])
        for year in range(1960, 2024):
            sheet.append(['HKG', year, 2 if year == 2022 else 1, 400])

    def test_volume_index_and_discovery(self):
        result = pwt_capital.parse(self.book)
        with patch.object(pwt_capital, 'selection', return_value=result):
            hit, = discover('derived_accounts', pwt_capital.KEY)
            data = download(**hit['parameters'])
            m = get_metadata(**hit['parameters'], downloaded=data)
        self.assertEqual(m['frequency'], 'annual')
        self.assertEqual(m['unit'], 'index')
        self.assertEqual(m['reference_period'], '2021')
        self.assertEqual(len(data['observations']), 64)
        self.assertEqual(data['observations'][-3]['value'], 100)
        self.assertEqual(data['observations'][-2]['value'], 50)

    def test_duplicate_or_invalid_deflator_rejected(self):
        sheet = self.book['Data']
        sheet.append(['HKG', 2023, 1, 10])
        with self.assertRaises(ValueError):
            pwt_capital.parse(self.book)
        sheet.delete_rows(sheet.max_row)
        sheet.cell(sheet.max_row, 3).value = 0
        with self.assertRaises(ValueError):
            pwt_capital.parse(self.book)
