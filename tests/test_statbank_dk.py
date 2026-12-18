import unittest
from unittest.mock import patch

from src.connection import statbank_dk
from src.connection.series import discover, download, get_metadata

META = {'id': 'FOLK1A', 'text': 'Population', 'unit': 'Number', 'variables': [
    {'id': 'OMRÅDE', 'time': False, 'values': [{'id': '000', 'text': 'All Denmark'}]},
    {'id': 'Tid', 'time': True, 'values': [{'id': '2024K1', 'text': '2024Q1'}]}]}
DATA = {'dataset': {'dimension': {
    'OMRÅDE': {'category': {'index': {'000': 0}}},
    'ContentsCode': {'category': {'index': {'FOLK1A': 0}}},
    'Tid': {'category': {'index': {'2024K1': 0, '2024K2': 1}}},
    'id': ['OMRÅDE', 'ContentsCode', 'Tid'], 'size': [1, 1, 2], 'role': {'time': ['Tid']}},
    'value': [10, None]}}

class StatBankTests(unittest.TestCase):
    def test_discover_download_metadata(self):
        with patch.object(statbank_dk, 'get_metadata', return_value=META), \
             patch.object(statbank_dk, 'get_data', return_value=DATA):
            hit = discover('statbank_dk', 'FOLK1A', members={'OMRÅDE': '000'})[0]
            result = download(**hit['parameters'])
            meta = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(result['observations'], [{'date': '2024-01-01', 'value': 10.0},
                                                  {'date': '2024-04-01', 'value': None}])
        self.assertEqual(meta['last_value'], 10)
        self.assertEqual(meta['unit'], 'Number')

    def test_rejects_incomplete_and_multiple_series(self):
        with patch.object(statbank_dk, 'get_metadata', return_value=META):
            with self.assertRaises(ValueError): statbank_dk.selection('FOLK1A', {})
            with self.assertRaises(ValueError): statbank_dk.selection('FOLK1A', {'OMRÅDE': '*'})
            multiple = {'dataset': {**DATA['dataset'], 'dimension': {
                **DATA['dataset']['dimension'], 'size': [1, 2, 2],
                'ContentsCode': {'category': {'index': {'A': 0, 'B': 1}}}}}}
            with patch.object(statbank_dk, 'get_data', return_value=multiple):
                with self.assertRaises(ValueError): statbank_dk.get_timeseries('FOLK1A', {'OMRÅDE': '000'})

    def test_post_sends_codes(self):
        with patch('src.connection.statbank_dk.requests.post') as post:
            statbank_dk.get_data('FOLK1A', {'OMRÅDE': '000', 'Tid': ['2024K1', '2024K4']})
            body = post.call_args.kwargs['json']
            self.assertEqual(body['variables'][0], {'code': 'OMRÅDE', 'values': ['000']})
            self.assertEqual(body['variables'][1]['values'], ['2024K1', '2024K4'])

if __name__ == '__main__': unittest.main()
