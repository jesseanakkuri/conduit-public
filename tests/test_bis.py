import unittest
from unittest.mock import Mock, patch

from src.connection import bis
from src.connection.series import discover, download, get_metadata

XML = '''<message xmlns:s="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure"
    xmlns:c="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">
<s:Dataflow id="TEST" agencyID="BIS" version="1.0">
    <c:Name>Test index</c:Name>
    <s:Structure><Ref id="DSD" agencyID="BIS" version="1.0"/></s:Structure>
</s:Dataflow>
<s:DataStructure id="DSD" agencyID="BIS" version="1.0">
    <s:DataStructureComponents>
        <s:DimensionList>
            <s:Dimension id="REF_AREA" position="2"/>
            <s:Dimension id="FREQ" position="1"/>
            <s:TimeDimension id="TIME_PERIOD" position="3"/>
        </s:DimensionList>
        <s:AttributeList>
            <s:Attribute id="UNIT_MEASURE">
                <s:LocalRepresentation><s:Enumeration>
                    <Ref id="CL_UNIT" agencyID="BIS" version="1.0"/>
                </s:Enumeration></s:LocalRepresentation>
            </s:Attribute>
        </s:AttributeList>
    </s:DataStructureComponents>
</s:DataStructure>
<s:Codelist id="CL_UNIT" agencyID="BIS" version="1.0">
    <s:Code id="882"><c:Name>Index, 2020 = 100</c:Name></s:Code>
</s:Codelist>
</message>'''
HEADER = 'FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,TITLE_TS,OBS_STATUS\n'


class BISTests(unittest.TestCase):
    def setUp(self):
        bis._versioned_structure.cache_clear()
        self.addCleanup(bis._versioned_structure.cache_clear)

    def test_discovery_download_and_metadata(self):
        structure = Mock(content=XML.encode())
        old = 'M,CA,2025-01,,882,Canada index,M\n'
        latest = 'M,CA,2025-02,102.4,882,Canada index,A\n'
        with patch.object(bis, '_get', side_effect=[
            structure, structure, structure, Mock(text=HEADER + latest + old),
            Mock(text=HEADER + latest),
        ]) as request:
            self.assertEqual(bis.search_dataflows('index')[0]['id'], 'TEST')
            hit, = discover('bis', 'TEST', members={'REF_AREA': 'CA', 'FREQ': 'M'})
            self.assertEqual(hit['parameters']['key'], 'M.CA')
            result = download(**hit['parameters'])
            metadata = get_metadata(**hit['parameters'], downloaded=result)
            self.assertEqual(request.call_args.args[0], 'data/dataflow/BIS/TEST/1.0/M.CA')
            self.assertEqual(request.call_args.kwargs['params']['lastNObservations'], 1)

        self.assertEqual(result['observations'], [
            {'date': '2025-01-01', 'value': None},
            {'date': '2025-02-01', 'value': 102.4},
        ])
        self.assertEqual(metadata['name_from_provider'], 'Canada index')
        self.assertEqual(metadata['reference_period'], '2020')
        self.assertEqual(metadata['evidence']['observation']['OBS_STATUS'], 'A')

    def test_bis_missing_nan_keeps_the_observation_date(self):
        with patch.object(bis, '_get', side_effect=[
            Mock(content=XML.encode()),
            Mock(text=HEADER + 'M,CA,2025-01,NaN,882,Canada index,M\n'),
        ]):
            result = download('bis', flow_id='TEST', version='1.0', key='M.CA')
        self.assertEqual(result['observations'], [{'date': '2025-01-01', 'value': None}])

    def test_rejects_a_mismatched_response(self):
        with patch.object(bis, '_get', side_effect=[
            Mock(content=XML.encode()),
            Mock(text=HEADER + 'M,US,2025-01,102,882,US index,A\n'),
        ]):
            with self.assertRaisesRegex(ValueError, 'does not match'):
                download('bis', flow_id='TEST', version='1.0', key='M.CA')
