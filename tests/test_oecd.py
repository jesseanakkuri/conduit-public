import unittest
from unittest.mock import Mock, patch

from src.connection import oecd
from src.connection.series import discover, download, get_metadata

XML = '''<message xmlns:s="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure"
    xmlns:c="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">
<s:Dataflow agencyID="OECD.TEST" id="DSD@FLOW" version="1.0">
    <c:Name>Test observations</c:Name>
    <s:Structure><Ref agencyID="OECD.TEST" id="DSD" version="1.0"/></s:Structure>
</s:Dataflow>
<s:DataStructure agencyID="OECD.TEST" id="DSD" version="1.0">
    <s:DataStructureComponents>
        <s:DimensionList>
            <s:Dimension id="FREQ" position="2"/>
            <s:Dimension id="REF_AREA" position="1"/>
            <s:TimeDimension id="TIME_PERIOD" position="3"/>
        </s:DimensionList>
    </s:DataStructureComponents>
</s:DataStructure>
</message>'''
FLOW = 'OECD.TEST,DSD@FLOW,1.0'
HEADER = 'DATAFLOW,REF_AREA,FREQ,TIME_PERIOD,OBS_VALUE\n'
CAN = 'OECD.TEST:DSD@FLOW(1.0),CAN,M,2026-01,5.1\n'


class OECDTests(unittest.TestCase):
    def setUp(self):
        oecd._structure.cache_clear()
        self.addCleanup(oecd._structure.cache_clear)

    def test_shared_discovery_download_and_metadata(self):
        structure = Mock(content=XML.encode())
        data = Mock(text=HEADER + CAN)
        with patch.object(oecd, '_get', side_effect=[structure, structure, data, data]) as request:
            flow, = oecd.search_dataflows('test observations')
            hit, = discover('oecd', flow['flow_ref'], members={'FREQ': 'M', 'REF_AREA': 'CAN'})
            self.assertEqual(hit['parameters']['key'], 'CAN.M')
            result = download(**hit['parameters'])
            metadata = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(request.call_args.args[0], f'data/{FLOW}/CAN.M')
        self.assertEqual(request.call_args.kwargs['params']['lastNObservations'], 1)
        self.assertEqual(result['observations'], [{'date': '2026-01-01', 'value': 5.1}])
        self.assertEqual(metadata['identifier_to_api'], hit['parameters'])
        self.assertEqual(metadata['frequency'], 'monthly')

    def test_batch_returns_explicit_empty_series(self):
        with patch.object(oecd, '_get', side_effect=[
            Mock(content=XML.encode()), Mock(text=HEADER + CAN),
        ]) as request:
            _, result = oecd.fetch_series(FLOW, ['CAN.M', 'NZL.M'], space='dcd-public')
        self.assertEqual(request.call_args.args[0], f'data/{FLOW}/CAN+NZL.M')
        self.assertEqual(request.call_args.kwargs['space'], 'dcd-public')
        self.assertEqual(result['NZL.M'], ({'REF_AREA': 'NZL', 'FREQ': 'M'}, []))
        self.assertEqual(len(result['CAN.M'][1]), 1)

    def test_batch_rejects_unrequested_rows_and_duplicate_dates(self):
        for text, error in [
            (HEADER + CAN.replace('CAN', 'USA'), 'does not match'),
            (HEADER + CAN + CAN, 'Duplicate OECD period'),
        ]:
            with self.subTest(error=error):
                oecd._structure.cache_clear()
                with patch.object(oecd, '_get', side_effect=[
                    Mock(content=XML.encode()), Mock(text=text),
                ]):
                    with self.assertRaisesRegex(ValueError, error):
                        oecd.fetch_series(FLOW, ['CAN.M'])
