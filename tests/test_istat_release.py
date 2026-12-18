import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.connection import istat_release
from src.connection.series import download


class _Sheet:
    def __init__(self, heading='GDP'):
        self.rows = [
            ['Table 3. GDP and expenditure components - chained volume measures (millions of euro - reference year 2020)'],
            ['', 'Seasonally and calendar adjusted data'],
            ['', '', heading], ['', '', ''],
            ['2024', '', 1000], ['', '', ''], ['24  I', '', 250], ['II', '', 260],
            ['Percentage changes on previous quarter', '', ''], ['24  I', '', 2.0],
        ]; self.nrows = len(self.rows)
    def row_values(self, index): return self.rows[index]
    def cell_value(self, row, col): return self.rows[row][col]


class IstatReleaseTests(unittest.TestCase):
    def check(self, heading):
        feed = ('<rss><channel><item><title>Quarterly national accounts – Q2 2024</title>'
                '<link>https://www.istat.it/en/press-release/gdp/</link>'
                '<pubDate>Tue, 01 Oct 2024 09:04:09 +0000</pubDate></item></channel></rss>')
        page = '<a href="/file.xls">Table GDP and expenditure components</a>'
        book = SimpleNamespace(sheet_by_name=lambda name: _Sheet(heading))
        with patch.object(istat_release, '_get', side_effect=[SimpleNamespace(content=feed.encode()),
                          SimpleNamespace(text=page), SimpleNamespace(content=b'xls')]), \
             patch.object(istat_release.xlrd, 'open_workbook', return_value=book):
            return download('istat_it', release_series='gdp_real')

    def test_only_quarterly_levels_are_read(self):
        self.assertEqual(self.check('GDP')['observations'], [
            {'date': '2024-01-01', 'value': 250.0}, {'date': '2024-04-01', 'value': 260.0}])

    def test_changed_heading_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'heading changed'):
            self.check('Other')

    def test_household_saving_rate_selection(self):
        feed = ('<rss><channel><item><title>Quarterly non-financial sector accounts – Q2 2026</title>'
                '<link>https://www.istat.it/en/press-release/sector/</link></item></channel></rss>')
        page = '<a href="/sector.xlsx">Tables</a>'
        book = MagicMock(); sheet = book.__getitem__.return_value
        values = {(4, 8): 'Gross saving rate (b)', (3, 3): 'Millions of euro - Seasonally adjusted data',
                  (3, 8): 'Percentage values'}
        sheet.cell.side_effect = lambda row, col: SimpleNamespace(value=values.get((row, col)))
        sheet.iter_rows.return_value = [(2026, 'Q1', 0, 0, 0, 0, None, 7.9),
                                        (None, 'Q2', 0, 0, 0, 0, None, 6.7)]
        with patch.object(istat_release, '_get', side_effect=[SimpleNamespace(content=feed.encode()),
                          SimpleNamespace(text=page), SimpleNamespace(content=b'xlsx')]), \
             patch.object(istat_release.openpyxl, 'load_workbook', return_value=book):
            result = download('istat_it', release_series='household_saving_rate')
        self.assertEqual(result['observations'][-1], {'date': '2026-04-01', 'value': 6.7})
        book.close.assert_called_once()


if __name__ == '__main__': unittest.main()
