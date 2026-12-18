from unittest.mock import patch
import unittest
from src.connection import cso_ie
from src.connection.series import discover, download, get_metadata

DATA = {'label': 'Example', 'id': ['sex', 'time', 'area'], 'size': [2, 2, 2],
        'role': {'time': ['time']}, 'dimension': {
            'sex': {'category': {'index': {'M': 0, 'F': 1}, 'label': {'F': 'Female'}}},
            'time': {'category': {'index': {'2023': 0, '2024': 1}}},
            'area': {'category': {'index': {'A': 0, 'B': 1}}}},
        'value': [0, 1, 2, 3, 4, 5, 6, 7]}


class CsoTests(unittest.TestCase):
    def test_single_series_roundtrip(self):
        with patch.object(cso_ie, 'get_metadata', return_value=DATA), patch.object(cso_ie, 'get_data', return_value=DATA):
            params = discover('cso_ie', 'TEST', members={'sex': 'F', 'area': 'B'})[0]['parameters']
            result = download(**params)
            self.assertEqual([r['value'] for r in result['observations']], [5, 7])
            self.assertEqual(get_metadata(**params, downloaded=result)['last_value'], 7)

    def test_incomplete_selection_rejected(self):
        with patch.object(cso_ie, 'get_metadata', return_value=DATA):
            with self.assertRaises(ValueError):
                discover('cso_ie', 'TEST', members={'sex': 'F'})

    def test_provider_quarter_codes_use_labels(self):
        data = {'label': 'Example', 'id': ['time', 'sex'], 'size': [2, 1],
                'role': {'time': ['time']}, 'dimension': {
                    'time': {'category': {'index': {'20251': 0, '20252': 1},
                                          'label': {'20251': '2025Q1', '20252': '2025Q2'}}},
                    'sex': {'category': {'index': {'-': 0}}}}, 'value': [1, 2]}
        with patch.object(cso_ie, 'get_data', return_value=data):
            self.assertEqual(cso_ie.get_timeseries('TEST', {'sex': '-'}), [('2025-01-01', 1), ('2025-04-01', 2)])
