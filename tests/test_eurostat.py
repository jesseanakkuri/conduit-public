import unittest
from unittest.mock import patch
from src.connection import eurostat
from src.connection.series import discover, download, get_metadata

DATA = {'label': 'GDP', 'id': ['geo', 'time'], 'size': [1, 2], 'dimension': {
    'geo': {'category': {'index': {'IT': 0}, 'label': {'IT': 'Italy'}}},
    'time': {'category': {'index': {'2024-Q1': 0, '2024-Q2': 1}}}}, 'value': {'1': 100}}

class EurostatTests(unittest.TestCase):
    def test_sparse_observations_and_metadata(self):
        with patch.object(eurostat, 'get_data', return_value=DATA):
            hit = discover('eurostat', 'namq_10_gdp', members={'geo': 'IT'})[0]
            result = download(**hit['parameters'])
            metadata = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(result['observations'], [{'date': '2024-01-01', 'value': None}, {'date': '2024-04-01', 'value': 100.0}])
        self.assertEqual(metadata['last_value'], 100)

    def test_rejects_unselected_dimensions(self):
        with patch('src.connection.eurostat.requests.get') as get:
            get.return_value.json.return_value = DATA
            with self.assertRaises(ValueError): eurostat.get_data('namq_10_gdp', {'unit': 'X'})

if __name__ == '__main__': unittest.main()
