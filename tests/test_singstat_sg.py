import unittest
from unittest.mock import patch

from src.connection import singstat_sg
from src.connection.series import discover, download, get_metadata
from src.database import open_registry, register, refresh

INFO = {'id': 'M123', 'title': 'CPI Monthly', 'frequency': 'Monthly', 'adjustmentType': 'Non-seasonally Adjusted', 'row': [
    {'seriesNo': '1', 'rowText': 'All Items', 'uoM': 'Index'},
    {'seriesNo': '1.0', 'rowText': 'Food', 'uoM': 'Index'}]}
DATA = {'id': 'M123', 'row': [{'seriesNo': '1.0', 'rowText': 'Food', 'uoM': 'Index', 'columns': [
    {'key': '2024 Feb', 'value': '1,234.5'}, {'key': '2024 Jan', 'value': 'na'}]}]}

class SingStatTests(unittest.TestCase):
    def test_discovery_download_and_registry(self):
        with patch.object(singstat_sg, 'get_metadata', return_value=INFO), patch.object(singstat_sg, '_get', return_value=DATA):
            hit = discover('singstat', 'M123', limit=2)[1]
            self.assertEqual(hit['parameters']['series_no'], '1.0')
            result = download(**hit['parameters'])
            self.assertEqual(result['observations'], [{'date': '2024-01-01', 'value': None}, {'date': '2024-02-01', 'value': 1234.5}])
            metadata = get_metadata(**hit['parameters'], downloaded=result)
            self.assertEqual(metadata['last_value'], 1234.5)
            self.assertEqual(metadata['evidence']['series']['uoM'], 'Index')
            with open_registry(':memory:') as db:
                sid = register(db, metadata)
                self.assertEqual(refresh(db, sid)['last_value'], 1234.5)

    def test_period_and_invalid_responses(self):
        self.assertEqual(singstat_sg.period_date('2024 2Q'), '2024-04-01')
        self.assertEqual(singstat_sg.period_date('2024 2H'), '2024-07-01')
        with self.assertRaises(ValueError): singstat_sg.period_date('2024 unknown')
        with patch.object(singstat_sg, '_get', return_value={'id': 'M123', 'row': [dict(DATA['row'][0], seriesNo='1')]}):
            with self.assertRaises(ValueError): singstat_sg.get_series('M123', '1.0')
        with patch.object(singstat_sg.requests, 'get') as get:
            get.return_value.json.return_value = {'StatusCode': 400, 'Data': 'Bad Request'}
            with self.assertRaises(ValueError): singstat_sg.search_tables('bad')
            self.assertEqual(get.call_args.kwargs['headers']['User-Agent'], 'Mozilla/5.0')

if __name__ == '__main__': unittest.main()
