import unittest
from unittest.mock import patch

from src.connection import cbs_nl
from src.connection.series import discover, download, get_metadata


class CBSConnectorTests(unittest.TestCase):
    def test_selection_download_metadata_and_pagination(self):
        class Response:
            def __init__(self, payload): self.payload = payload
            def raise_for_status(self): pass
            def json(self): return self.payload

        def request(url, params=None, timeout=None):
            if url.endswith('/DataProperties'):
                return Response({'value': [{'Key': 'Periods', 'Type': 'TimeDimension'},
                    {'Key': 'TypeOfData', 'Type': 'Dimension'},
                    {'Key': 'GDP', 'Type': 'Topic', 'Title': 'GDP', 'Unit': 'euros'}]})
            if url.endswith('/TypeOfData'):
                return Response({'value': [{'Key': 'A ', 'Title': 'Actual'}]})
            if url.endswith('/TableInfos'):
                return Response({'value': [{'Title': 'Economy'}]})
            if url.endswith('/TypedDataSet'):
                self.assertIn("TypeOfData eq 'A '", params['$filter'])
                return Response({'value': [{'Periods': '2025KW01', 'TypeOfData': 'A ', 'GDP': 2}],
                                 'odata.nextLink': '?page=2'})
            if url.endswith('?page=2'):
                return Response({'value': [{'Periods': '2025KW02', 'TypeOfData': 'A ', 'GDP': None}]})
            raise AssertionError(url)

        with patch('src.connection.cbs_nl.requests.get', side_effect=request):
            hit = discover('cbs_nl', '85879ENG', members={'measure': 'GDP', 'TypeOfData': 'A '})[0]
            result = download(**hit['parameters'])
            metadata = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(result['observations'], [{'date': '2025-01-01', 'value': 2.0},
                                                   {'date': '2025-04-01', 'value': None}])
        self.assertEqual(metadata['last_value'], 2.0)
        self.assertEqual(metadata['unit'], 'euros')

    def test_mixed_frequency_selection_and_identity(self):
        props = [{'Key': 'Periods', 'Type': 'TimeDimension'},
                 {'Key': 'GDP', 'Type': 'Topic', 'Title': 'GDP'}]
        rows = [{'Periods': '2025JJ00', 'GDP': 100},
                {'Periods': '2025KW01', 'GDP': 20},
                {'Periods': '2025KW02', 'GDP': 25}]
        with patch.object(cbs_nl, 'get_properties', return_value=props), \
             patch.object(cbs_nl, 'get_table_info', return_value={'Title': 'GDP'}), \
             patch.object(cbs_nl, '_pages', return_value=iter(rows)):
            result = cbs_nl.get_timeseries('85879ENG', 'GDP', {}, 'quarterly')
        self.assertEqual(result, [('2025-01-01', 20), ('2025-04-01', 25)])
        with patch.object(cbs_nl, 'get_properties', return_value=props), \
             patch.object(cbs_nl, 'get_table_info', return_value={'Title': 'GDP'}), \
             patch.object(cbs_nl, '_pages', return_value=iter(rows)):
            with self.assertRaises(ValueError):
                cbs_nl.get_timeseries('85879ENG', 'GDP', {})
        self.assertNotEqual(cbs_nl.identifier('85879ENG', 'GDP', {}, 'annual'),
                            cbs_nl.identifier('85879ENG', 'GDP', {}, 'quarterly'))

    def test_rejects_unsupported_period_and_incomplete_selection(self):
        with self.assertRaises(ValueError): cbs_nl.period_date('2025WK01')
        with patch.object(cbs_nl, 'get_properties', return_value=[
            {'Key': 'Periods', 'Type': 'TimeDimension'}, {'Key': 'Region', 'Type': 'GeoDimension'},
            {'Key': 'GDP', 'Type': 'Topic'}]):
            with self.assertRaises(ValueError): cbs_nl.selection('85879ENG', 'GDP', {})


if __name__ == '__main__': unittest.main()
