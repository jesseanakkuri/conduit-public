import unittest
from unittest.mock import Mock, patch

from src.connection import imf
from src.connection.series import discover, download, get_metadata

XML = '''<message xmlns:s="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure"
    xmlns:c="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">
<s:Dataflow agencyID="IMF.RES" id="WEO" version="9.0.0">
    <c:Name>World Economic Outlook</c:Name>
    <s:Structure><Ref agencyID="IMF.RES" id="DSD" version="9.0.0"/></s:Structure>
</s:Dataflow>
<s:DataStructure agencyID="IMF.RES" id="DSD" version="9.0.0">
    <s:DataStructureComponents>
        <s:DimensionList>
            <s:Dimension id="COUNTRY" position="0">
                <s:ConceptIdentity>
                    <Ref agencyID="IMF.RES" maintainableParentID="CS" maintainableParentVersion="1.0" id="COUNTRY"/>
                </s:ConceptIdentity>
            </s:Dimension>
            <s:Dimension id="FREQUENCY" position="1"/>
            <s:TimeDimension id="TIME_PERIOD"/>
        </s:DimensionList>
    </s:DataStructureComponents>
</s:DataStructure>
<s:ConceptScheme agencyID="IMF.RES" id="CS" version="1.0">
    <s:Concept id="COUNTRY">
        <s:CoreRepresentation>
            <s:Enumeration><Ref agencyID="IMF.RES" id="CL_COUNTRY" version="1.0"/></s:Enumeration>
        </s:CoreRepresentation>
    </s:Concept>
</s:ConceptScheme>
<s:Codelist agencyID="IMF.RES" id="CL_COUNTRY" version="1.0">
    <s:Code id="USA"><c:Name>United States</c:Name></s:Code>
</s:Codelist>
</message>'''
HEADER = 'DATAFLOW,COUNTRY,FREQUENCY,TIME_PERIOD,OBS_VALUE,LATEST_ACTUAL_ANNUAL_DATA,PUBLICATION_DATE\n'
ACTUAL = 'IMF.RES:WEO(9.0.0),USA,A,2025,2.1,2025,2026-10-13\n'
ESTIMATE = 'IMF.RES:WEO(9.0.0),USA,A,2026,2.3,2025,2026-10-13\n'


class IMFTests(unittest.TestCase):
    def setUp(self):
        imf._structure.cache_clear()
        self.addCleanup(imf._structure.cache_clear)

    def test_discovers_labels_and_preserves_weo_cutoff_and_observations(self):
        structure = Mock(content=XML.encode())
        with patch.object(imf, '_get', side_effect=[
            structure, structure, Mock(text=HEADER + ACTUAL + ESTIMATE), Mock(text=HEADER + ESTIMATE),
        ]) as request:
            flow, = imf.search_dataflows('world outlook')
            hit, = discover('imf', flow['flow_ref'], members={'COUNTRY': 'USA', 'FREQUENCY': 'A'})
            result = download(**hit['parameters'])
            metadata = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(hit['parameters']['key'], 'USA.A')
        self.assertEqual(request.call_args.args[0], 'data/IMF.RES,WEO,9.0.0/USA.A')
        self.assertEqual(request.call_args.kwargs['accept'], imf.DATA_CSV)
        self.assertEqual(metadata['geography'], 'United States')
        self.assertEqual(metadata['evidence']['latest_actual_year'], 2025)
        self.assertEqual(metadata['evidence']['observation']['PUBLICATION_DATE'], '2026-10-13')
        self.assertEqual(result['observations'], [
            {'date': '2025-01-01', 'value': 2.1},
            {'date': '2026-01-01', 'value': 2.3},
        ])

    def test_download_normalizes_sdmx_reporting_month(self):
        monthly = ACTUAL.replace(',A,2025,', ',M,2025-M03,')
        with patch.object(imf, '_get', side_effect=[
            Mock(content=XML.encode()), Mock(text=HEADER + monthly),
        ]):
            result = download('imf', flow_ref='IMF.RES,WEO,9.0.0', key='USA.M')
        self.assertEqual(result['observations'], [{'date': '2025-03-01', 'value': 2.1}])

    def test_dataset_metadata_alone_means_no_observations(self):
        dataset_only = 'IMF.RES:WEO(9.0.0),USA,,,,,2026-10-13\n'
        with patch.object(imf, '_get', side_effect=[
            Mock(content=XML.encode()), Mock(text=HEADER + dataset_only),
        ]):
            with self.assertRaisesRegex(ValueError, 'No observations for IMF selection'):
                download('imf', flow_ref='IMF.RES,WEO,9.0.0', key='USA.A')

    def test_rejects_data_from_a_different_flow_version(self):
        with patch.object(imf, '_get', side_effect=[
            Mock(content=XML.encode()), Mock(text=HEADER + ACTUAL.replace('(9.0.0)', '(8.0.0)')),
        ]):
            with self.assertRaisesRegex(ValueError, 'does not match'):
                download('imf', flow_ref='IMF.RES,WEO,9.0.0', key='USA.A')
