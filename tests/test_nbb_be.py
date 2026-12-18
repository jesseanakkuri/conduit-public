import unittest
from unittest.mock import patch

from src.connection import nbb_be
from src.connection.series import discover, download, get_metadata


class NBBTests(unittest.TestCase):
    def test_search_discover_download_and_metadata(self):
        structure = {'dataflows': [{'name': 'GDP'}], 'dataStructures': [{'dataStructureComponents': {'dimensionList': {'dimensions': [
            {'id': 'FREQ', 'position': 0}, {'id': 'INDICATOR', 'position': 1}]}}}]}
        class Response:
            def __init__(self, payload=None, text=''): self.payload, self.text = payload, text
            def raise_for_status(self): pass
            def json(self): return self.payload
        def get(url, headers=None, params=None, timeout=None):
            if url.endswith('/dataflow/all/all/latest'):
                return Response({'data': {'dataflows': [{'id': 'GDP', 'agencyID': 'BE2', 'version': '1.0', 'name': 'GDP data'}]}})
            if '/dataflow/BE2/GDP/1.0' in url: return Response({'data': structure})
            if '/data/BE2,GDP,1.0/Q.B1G' in url:
                return Response(text='FREQ,INDICATOR,TIME_PERIOD,OBS_VALUE,OBS_STATUS\nQ,B1G,2025-Q2,12.5,P\nQ,B1G,2025-Q1,10,A\n')
            raise AssertionError(url)
        with patch('src.connection.nbb_be.requests.get', side_effect=get):
            self.assertEqual(nbb_be.search_dataflows('gdp')[0]['id'], 'GDP')
            hit = discover('nbb_be', 'BE2,GDP,1.0', members={'FREQ': 'Q', 'INDICATOR': 'B1G'})[0]
            result = download(**hit['parameters'])
            meta = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(result['observations'], [{'date': '2025-01-01', 'value': 10.0}, {'date': '2025-04-01', 'value': 12.5}])
        self.assertEqual(meta['last_value'], 12.5)
        self.assertEqual(meta['evidence']['observation']['OBS_STATUS'], 'P')

    def test_rejects_ambiguous_and_mismatched_series(self):
        info = {'dimensions': [{'id': 'FREQ', 'position': 0}], 'structure': {'dataflows': []}}
        with patch.object(nbb_be, 'get_dimensions', return_value=info):
            with self.assertRaises(ValueError): nbb_be.series_parameters('BE2,GDP,1.0', {})
            with self.assertRaises(ValueError): nbb_be.single_series('BE2', 'GDP', '1.0', '')
            class Response: text = 'FREQ,TIME_PERIOD,OBS_VALUE\nA,2025,1\n'
            with patch.object(nbb_be, '_get', return_value=Response()):
                with self.assertRaises(ValueError): nbb_be.single_series('BE2', 'GDP', '1.0', 'Q')


if __name__ == '__main__': unittest.main()
