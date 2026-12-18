import unittest
from unittest.mock import patch
from types import SimpleNamespace

from src.connection import stats_nz
from src.connection.series import discover, download, get_metadata

XML = b'''<message xmlns:s="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure" xmlns:c="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common"><s:Dataflow id="MAN" agencyID="STATSNZ" version="1.0"><c:Name>Manufacturing</c:Name><s:Structure><Ref id="DSD" agencyID="STATSNZ" version="1.0"/></s:Structure></s:Dataflow><s:Dataflow><Ref id="MAN"/></s:Dataflow><s:DataStructure id="DSD" agencyID="STATSNZ" version="1.0"><s:DimensionList><s:Dimension id="FREQ" position="1"><s:LocalRepresentation><s:Enumeration><Ref agencyID="STATSNZ" id="CL_FREQ" version="1.0"/></s:Enumeration></s:LocalRepresentation></s:Dimension><s:Dimension id="MEASURE" position="2"/></s:DimensionList></s:DataStructure><s:Codelist agencyID="STATSNZ" id="CL_FREQ" version="1.0"><s:Code id="Q"><c:Name>Quarterly</c:Name></s:Code></s:Codelist></message>'''
INFO = {'id': 'MAN', 'version': '1.0', 'title': 'Manufacturing', 'dimensions': [
    {'id': 'FREQ', 'position': 1, 'codes': {'Q': 'Quarterly'}},
    {'id': 'MEASURE', 'position': 2, 'codes': {}}]}


class StatsNZTests(unittest.TestCase):
    def test_flow_structure_and_selection(self):
        with patch.object(stats_nz, '_get', return_value=SimpleNamespace(content=XML)):
            self.assertEqual(stats_nz.search_dataflows('manufacturing')[0]['id'], 'MAN')
            self.assertEqual(stats_nz.get_dimensions('MAN'), INFO)
            hit = discover('stats_nz', 'MAN', members={'FREQ': 'Q', 'MEASURE': 'SALES'})[0]
            self.assertEqual(hit['parameters']['key'], 'Q.SALES')
            with self.assertRaises(ValueError):
                discover('stats_nz', 'MAN', members={'FREQ': 'Q'})

    def test_download_metadata_and_reject_mixed_series(self):
        csv = 'FREQ,MEASURE,TIME_PERIOD,OBS_VALUE\nQ,SALES,2024-Q1,5\nQ,SALES,2024-Q2,\n'
        with patch.object(stats_nz, 'get_dimensions', return_value=INFO), patch.object(stats_nz, '_get', return_value=SimpleNamespace(text=csv)):
            params = {'agency': 'stats_nz', 'flow_id': 'MAN', 'version': '1.0', 'key': 'Q.SALES'}
            result = download(**params)
            meta = get_metadata(**params, downloaded=result)
            self.assertEqual(result['observations'], [{'date': '2024-01-01', 'value': 5.0}, {'date': '2024-04-01', 'value': None}])
            self.assertEqual(meta['last_value'], 5)
        with patch.object(stats_nz, 'get_dimensions', return_value=INFO), patch.object(stats_nz, '_get', return_value=SimpleNamespace(text=csv.replace('Q,SALES,2024-Q2', 'Q,OTHER,2024-Q2'))):
            with self.assertRaises(ValueError):
                download(**params)

    def test_annual_dimension_download_and_metadata(self):
        info = {'id': 'BDS', 'version': '1.0', 'title': 'Enterprises', 'dimensions': [
            {'id': 'INDUSTRY', 'position': 1, 'codes': {'TOTAL': 'Total'}},
            {'id': 'YEAR_BDS', 'position': 2, 'codes': {'2020': '2020', '2021': '2021'}},
            {'id': 'MEASURE', 'position': 3, 'codes': {'COUNT': 'Count'}}]}
        csv = 'INDUSTRY,YEAR_BDS,MEASURE,OBS_VALUE\nTOTAL,2020,COUNT,5\nTOTAL,2021,COUNT,6\n'
        with patch.object(stats_nz, 'get_dimensions', return_value=info), patch.object(stats_nz, '_get', return_value=SimpleNamespace(text=csv)):
            hit = discover('stats_nz', 'BDS', members={'INDUSTRY': 'TOTAL', 'MEASURE': 'COUNT'})[0]
            self.assertEqual(hit['parameters']['key'], 'TOTAL..COUNT')
            result = download(**hit['parameters'])
            self.assertEqual(result['observations'], [{'date': '2020-01-01', 'value': 5.0}, {'date': '2021-01-01', 'value': 6.0}])
            self.assertEqual(get_metadata(**hit['parameters'], downloaded=result)['last_value'], 6)
            with self.assertRaises(ValueError):
                download(agency='stats_nz', flow_id='BDS', version='1.0', key='..COUNT')
        with patch.object(stats_nz, 'get_dimensions', return_value=info), patch.object(stats_nz, '_get', return_value=SimpleNamespace(text=csv.replace('TOTAL,2021', 'OTHER,2021'))):
            with self.assertRaises(ValueError):
                download(**hit['parameters'])
        info['dimensions'][1]['codes']['2020'] = 'Year ended December 2019'
        with patch.object(stats_nz, 'get_dimensions', return_value=info):
            with self.assertRaisesRegex(ValueError, 'unambiguously'):
                discover('stats_nz', 'BDS', members={'INDUSTRY': 'TOTAL', 'MEASURE': 'COUNT'})

    def test_auth_header(self):
        with patch.dict('os.environ', {'STATS_NZ_API_KEY': 'test'}), patch('src.connection.stats_nz.requests.get') as get:
            stats_nz._get('dataflow/STATSNZ/all/latest')
            self.assertEqual(get.call_args.kwargs['headers']['Ocp-Apim-Subscription-Key'], 'test')


if __name__ == '__main__':
    unittest.main()
