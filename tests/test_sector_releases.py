import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import openpyxl
from src.connection import japan_cabinet as jp, statistik_at_sector as at
from src.connection.series import get_metadata, download


def japan_workbook():
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = '季調系列 Seasonally adjusted series'
    sheet.cell(4, 1, 'Seasonally Adjusted Series')
    sheet.cell(6, 12, '(Billion Yen)')
    sheet.cell(8, 9, 'Nominal disposable income')
    sheet.cell(8, 14, 'Saving ratio (%)')
    for r, period, income, rate in [(9, '2026/ 1- 3.', 1000, 5), (10, '4- 6.', 1200, 6)]:
        sheet.cell(r, 1, period); sheet.cell(r, 9, income); sheet.cell(r, 14, rate)
    sheet.cell(12, 1, 'Time series data are annualized.')
    output = io.BytesIO(); book.save(output)
    return output.getvalue()

class SectorReleaseTests(unittest.TestCase):
    def test_japan_workbook_rates_and_income_have_distinct_units(self):
        url = 'https://www.esri.cao.go.jp/jp/sna/data/data_list/kakei/files/2026/tables/kakei_26q2.xlsx'
        with patch.object(jp, '_links', return_value=[(url, 'Tables')]), \
             patch.object(jp, '_get', return_value=SimpleNamespace(content=japan_workbook())):
            rate = get_metadata('japan_cabinet', headline_series='household_saving_rate')
            income = get_metadata('japan_cabinet', headline_series='household_disposable_income')
            data = download('japan_cabinet', headline_series='household_saving_rate')
        self.assertEqual((rate['unit'], rate['measure_type'], rate['annualization']), ('percent', 'rate', 'not_applicable'))
        self.assertEqual((income['unit'], income['scalar_unit'], income['annualization']), ('JPY', 1000000000, 'annual_rate'))
        self.assertEqual(data['observations'][-1], {'date': '2026-04-01', 'value': 6.0})

    def test_austrian_saving_rate_and_duplicate_period_rejected(self):
        url = '/fileadmin/pages/225/nichtfinanzielle_konten_saison_und_arbeitstagsbereinigt_1999Q1_2026Q2.ods'
        page = '<a href="' + url + '">data</a>'
        rows = [['Ausgewählte Kennzahlen, saisonbereinigt, in Prozent', '', ''],
                ['s', '2026Q1', '2026Q2'], ['Sparquote, brutto5)', 13.6, 14.1],
                ['Bruttosparen in Relation zum verfügbaren Einkommen']]
        class Book:
            sheet_names = ['Indikatoren']
            def get_sheet_by_name(self, name):
                return SimpleNamespace(to_python=lambda **kw: rows)
            def close(self): pass
        def fetch(url):
            return SimpleNamespace(text=page, content=b'fake')
        with patch.object(at, '_get', side_effect=fetch), patch.object(at.CalamineWorkbook, 'from_filelike', return_value=Book()):
            data = download('statistik_at', release_series='household_saving_rate')
            self.assertEqual(data['observations'][-1], {'date': '2026-04-01', 'value': 14.1})
            rows[1][2] = '2026Q1'
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                at.get_series('household_saving_rate')

class IstatAnnualTests(unittest.TestCase):
    def test_annual_compensation_parses_numeric_and_annotated_years(self):
        from src.connection import istat_release
        sheet_rows = [
            ['Tavola 14. Redditi da lavoro dipendente per attività economica - Valori a prezzi correnti (milioni di euro)', '', ''],
            ['', '', ''], ['', '', ''], ["ATTIVITA' ECONOMICHE", 2024.0, '2025 (a)'],
            ['Totale', 868445.0, 902086.4],
        ]
        class Sheet:
            nrows = len(sheet_rows)
            def cell_value(self, row, col): return sheet_rows[row][col]
            def row_values(self, row): return sheet_rows[row]
        class Book:
            def sheet_by_name(self, name): return Sheet()
        url = 'https://www.istat.it/wp-content/uploads/tables.xls'
        def fetch(target):
            return SimpleNamespace(text=f'<a href="{url}">Tavole</a>', content=b'data')
        with patch.object(istat_release, '_get', side_effect=fetch), \
             patch.object(istat_release.xlrd, 'open_workbook', return_value=Book()):
            m = get_metadata('istat_it', release_series='annual_compensation')
            data = download('istat_it', release_series='annual_compensation')
        self.assertEqual(m['frequency'], 'annual')
        self.assertEqual(data['observations'][-1], {'date': '2025-01-01', 'value': 902086.4})


if __name__ == '__main__':
    unittest.main()
