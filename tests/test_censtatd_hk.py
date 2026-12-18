import unittest
from unittest.mock import patch

from src.connection import censtatd_hk as hk
from src.connection.series import discover, download, get_metadata
from src.database import open_registry, register, refresh

PAYLOAD = {'header': {'status': {'code': 0}, 'title': 'Example GDP', 'tablenote': ['r revised'], 'source': 'C&SD'}, 'dataSet': [
    {'sv': 'CUR', 'svDesc': 'HK$ million', 'freq': 'Q', 'period': '202403', 'figure': 12, 'sd_value': 'r'},
    {'sv': 'CUR', 'svDesc': 'HK$ million', 'freq': 'Q', 'period': '202406', 'figure': '', 'sd_value': 'N.A.'},
    {'sv': 'CUR', 'svDesc': 'Year-on-year % change', 'freq': 'Q', 'period': '202403', 'figure': 2, 'sd_value': ''}]}

class HongKongTests(unittest.TestCase):
    def test_discovery_download_metadata_and_registry(self):
        with patch.object(hk, 'get_table', return_value=PAYLOAD):
            hits = discover('censtatd', '310-31001', members={'sv': 'CUR', 'svDesc': 'HK$ million', 'freq': 'Q'})
            result = download(**hits[0]['parameters'])
            self.assertEqual(result['observations'], [{'date': '2024-01-01', 'value': 12.0}, {'date': '2024-04-01', 'value': None}])
            metadata = get_metadata(**hits[0]['parameters'], downloaded=result)
            self.assertEqual(metadata['evidence']['observation_flags'][0]['sd_value'], 'r')
            with open_registry(':memory:') as db:
                sid = register(db, metadata)
                self.assertEqual(refresh(db, sid)['last_value'], 12)

    def test_industry_dimension_keeps_series_separate(self):
        sample = dict(PAYLOAD, dataSet=[
            dict(PAYLOAD['dataSet'][0], IND='FOOD', INDDesc='Food'),
            dict(PAYLOAD['dataSet'][0], IND='TEXT', INDDesc='Textiles', figure=20)])
        with patch.object(hk, 'get_table', return_value=sample):
            hits = discover('censtatd', '310-31001', members={'IND': 'FOOD'})
            self.assertEqual(len(hits), 1)
            self.assertEqual(download(**hits[0]['parameters'])['observations'][0]['value'], 12)
            self.assertIn('Food', hits[0]['title'])
            with self.assertRaises(ValueError):
                hk.selection('310-31001', 'CUR', 'HK$ million', 'Q')

    def test_duplicate_and_period_validation(self):
        self.assertEqual(hk.period_date('202410', 'M'), '2024-10-01')
        self.assertEqual(hk.period_date('202401', 'M3M'), '2024-01-01')
        self.assertEqual(hk.period_date('2024', 'Y'), '2024-01-01')
        with self.assertRaises(ValueError): hk.period_date('202402', 'Q')
        duplicate = dict(PAYLOAD, dataSet=PAYLOAD['dataSet'] + [PAYLOAD['dataSet'][0]])
        with patch.object(hk, 'get_table', return_value=duplicate):
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                hk.selection('310-31001', 'CUR', 'HK$ million', 'Q')

    def test_catalogue_extracts_only_web_tables(self):
        response = {'success': True, 'result': {'results': [{'title': 'GDP', 'name': 'gdp', 'resources': [
            {'url': 'https://www.censtatd.gov.hk/en/web_table.html?id=310-31001&download_csv=1'},
            {'url': 'https://example.com/en/web_table.html?id=999-99999'}]}]}}
        with patch.object(hk.requests, 'get') as get:
            get.return_value.json.return_value = response
            self.assertEqual(hk.search_tables('GDP')[0]['id'], '310-31001')
            self.assertEqual(len(hk.search_tables('GDP')), 1)

if __name__ == '__main__': unittest.main()
