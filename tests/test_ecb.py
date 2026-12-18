import unittest
from unittest.mock import patch

from src.connection import ecb
from src.connection.series import discover, download, get_metadata


XML = '''<message xmlns:s="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure" xmlns:c="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">
<s:Dataflow id="ICP" agencyID="ECB" version="1.0"><c:Name xml:lang="en">Inflation</c:Name><s:Structure><Ref id="DSD" agencyID="ECB" version="1.0"/></s:Structure></s:Dataflow>
<s:DataStructure id="DSD" agencyID="ECB" version="1.0"><s:DimensionList>
<s:Dimension id="AREA" position="2"/><s:Dimension id="FREQ" position="1"><s:LocalRepresentation><s:Enumeration><Ref id="CL_FREQ" agencyID="ECB" version="1.0"/></s:Enumeration></s:LocalRepresentation></s:Dimension>
<s:TimeDimension id="TIME_PERIOD" position="3"/></s:DimensionList></s:DataStructure>
<s:Codelist id="CL_FREQ" agencyID="ECB" version="1.0"><s:Code id="M"><c:Name xml:lang="en">Monthly</c:Name></s:Code></s:Codelist></message>'''


class ECBTests(unittest.TestCase):
    def test_search_discover_download_and_metadata(self):
        class Response:
            content = XML.encode()
            text = 'FREQ,AREA,TIME_PERIOD,OBS_VALUE,OBS_STATUS\nM,U2,2025-02,12.5,P\nM,U2,2025-01,10,A\n'
            def raise_for_status(self): pass
        with patch('src.connection.ecb.requests.get', return_value=Response()) as get:
            self.assertEqual(ecb.search_dataflows('inflation')[0]['dsd_id'], 'DSD')
            hit = discover('ecb', 'ICP', members={'AREA': 'U2', 'FREQ': 'M'})[0]
            self.assertEqual(hit['parameters']['key'], 'M.U2')
            result = download(**hit['parameters'])
            meta = get_metadata(**hit['parameters'], downloaded=result)
            self.assertTrue(any('data/ECB,ICP,1.0/M.U2' in call.args[0] for call in get.call_args_list))
        self.assertEqual(result['observations'], [{'date': '2025-01-01', 'value': 10.0}, {'date': '2025-02-01', 'value': 12.5}])
        self.assertEqual(meta['evidence']['observation']['OBS_STATUS'], 'P')
        self.assertEqual(meta['evidence']['labels']['FREQ'], 'Monthly')

    def test_rejects_ambiguous_and_mismatched_series(self):
        info = {'version': '1.0', 'title': 'Test', 'dimensions': [{'id': 'FREQ', 'position': 1, 'codes': {'M': 'Monthly'}}]}
        with patch.object(ecb, 'get_dimensions', return_value=info):
            with self.assertRaises(ValueError): ecb.series_parameters('ICP', {})
            with self.assertRaises(ValueError): ecb.series_parameters('ICP', {'FREQ': 'Q'})
            with self.assertRaises(ValueError): ecb.single_series('ICP', '1.0', '')
            class Response: text = 'FREQ,TIME_PERIOD,OBS_VALUE\nQ,2025-01,1\n'
            with patch.object(ecb, '_get', return_value=Response()):
                with self.assertRaises(ValueError): ecb.single_series('ICP', '1.0', 'M')


if __name__ == '__main__': unittest.main()
