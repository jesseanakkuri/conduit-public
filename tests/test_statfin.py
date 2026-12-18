import unittest
from unittest.mock import patch
from src.connection import statfin
from src.connection.series import discover, download, get_metadata

META = {'title': 'Population', 'variables': [
    {'code': 'Year', 'time': True, 'values': ['2024', '2025'], 'valueTexts': ['2024', '2025']},
    {'code': 'Sex', 'values': ['SSS'], 'valueTexts': ['Total']}]}
DATA = {'id': ['Year', 'Sex'], 'size': [2, 1], 'dimension': {
    'Year': {'category': {'index': {'2024': 0, '2025': 1}}},
    'Sex': {'category': {'index': {'SSS': 0}}}}, 'value': [100, None]}

class StatFinTests(unittest.TestCase):
    def test_discovery_and_download(self):
        with patch.object(statfin, 'get_metadata', return_value=META), patch.object(statfin, 'get_data', return_value=DATA):
            hit = discover('statfin', 'vaerak/11rb.px', members={'Sex': 'SSS'})[0]
            result = download(**hit['parameters'])
            metadata = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(result['observations'], [{'date': '2024-01-01', 'value': 100.0}, {'date': '2025-01-01', 'value': None}])
        self.assertEqual(metadata['last_value'], 100)
        self.assertEqual(metadata['provider'], 'Statistics Finland')

    def test_selection_and_path_validation(self):
        with patch.object(statfin, 'get_metadata', return_value=META):
            with self.assertRaises(ValueError): statfin.selection('vaerak/11rb.px', {})
            with self.assertRaises(ValueError): statfin.selection('vaerak/11rb.px', {'Sex': '*'})
        for path in ('../11rb.px', 'https://example.com/test.px', 'vaerak/11rb'):
            with self.assertRaises(ValueError): statfin._url(path)

    def test_post_query(self):
        with patch('src.connection.statfin.requests.post') as post:
            statfin.get_data('vaerak/11rb.px', {'Year': {'filter': 'top', 'values': ['2']}})
            self.assertEqual(post.call_args.kwargs['json']['query'][0]['selection'], {'filter': 'top', 'values': ['2']})

if __name__ == '__main__': unittest.main()
