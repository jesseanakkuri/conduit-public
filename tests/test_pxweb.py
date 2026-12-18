import unittest
from unittest.mock import patch

from src.connection.pxweb import PxWebV2Client, period_date
from src.connection.series import discover, download, get_metadata

META = {"label": "CPI", "id": ["Group", "ContentsCode", "Tid"],
        "role": {"time": ["Tid"], "metric": ["ContentsCode"]},
        "dimension": {"Group": {"category": {"index": {"00": 0}, "label": {"00": "All"}}},
                      "ContentsCode": {"category": {"index": {"CPI": 0}, "label": {"CPI": "Index"},
                                                    "unit": {"CPI": {"base": "index"}}}},
                      "Tid": {"category": {"index": {"2025M01": 0, "2025M02": 1}}}}}
DATA = {"id": ["Group", "ContentsCode", "Tid"], "size": [1, 1, 2],
        "dimension": META["dimension"], "value": {"0": 101.5}}

class PxWebTests(unittest.TestCase):
    def test_shared_series(self):
        for agency in ("scb", "ssb"):
            with self.subTest(agency=agency), patch.object(PxWebV2Client, 'get_metadata', return_value=META), \
                 patch.object(PxWebV2Client, 'get_jsonstat2', return_value=DATA):
                hit = discover(agency, "03013", members={"Group": "00", "ContentsCode": "CPI"})[0]
                result = download(**hit['parameters'])
                meta = get_metadata(**hit['parameters'], downloaded=result)
                self.assertEqual(result['observations'], [{'date': '2025-01-01', 'value': 101.5},
                                                          {'date': '2025-02-01', 'value': None}])
                self.assertEqual(meta['unit'], 'index')
                self.assertEqual(meta['last_value'], 101.5)

    def test_csv_preserves_codes_and_numeric_observations(self):
        from types import SimpleNamespace
        csv = "Group;2025M01\n00;101.5\n"
        with patch.object(PxWebV2Client, "get_metadata", return_value=META), \
             patch.object(PxWebV2Client, "_data", return_value=SimpleNamespace(text=csv)):
            frame = PxWebV2Client("SE").get_dataframe("TAB123", {})
        self.assertEqual(frame.loc[0, "Group"], "00")
        self.assertEqual(frame.loc[0, "2025M01"], 101.5)

    def test_selection_rejects_incomplete_and_multiple(self):
        with patch.object(PxWebV2Client, 'get_metadata', return_value=META):
            with self.assertRaises(ValueError): discover('ssb', '03013', members={'Group': '00'})
            with self.assertRaises(ValueError): discover('ssb', '03013', members={'Group': '*', 'ContentsCode': 'CPI'})

    def test_request_expression_and_endpoints(self):
        client = PxWebV2Client('se')
        with patch.object(client, '_get') as get:
            client.get_jsonstat2('TAB123', {'Tid': ['range(2020,2022)', '2023']})
            self.assertEqual(get.call_args.args[1]['valueCodes[Tid]'], '[range(2020,2022)],2023')
        self.assertEqual(client.base_url, 'https://statistikdatabasen.scb.se/api/v2')
        self.assertEqual(period_date('2025K2'), '2025-04-01')
        with self.assertRaises(ValueError): period_date('2025W01')

if __name__ == '__main__': unittest.main()
