import unittest
from unittest.mock import patch

from src.connection import swiss_fso
from src.connection.series import discover, download, get_metadata
from config.harmonization import resolve_fields

STRUCTURE = {"data": {"dataflows": [{"id": "FLOW", "agencyID": "CH1.SUS", "version": "1.0.0", "name": "Example"}],
    "dataStructures": [{"dataStructureComponents": {"dimensionList": {"dimensions": [
        {"id": "AREA", "position": 2}, {"id": "FREQ", "position": 1}]}}}], "codelists": []}}
CSV = "FREQ,AREA,TIME_PERIOD,OBS_VALUE\nQ,CH,2023-Q2,2.5\nQ,CH,2023-Q1,1\n"


class Response:
    def __init__(self, payload=None, text=""):
        self.payload, self.text = payload, text
    def raise_for_status(self):
        pass
    def json(self):
        return self.payload


class SwissFSOTests(unittest.TestCase):
    def test_discovery_download_and_metadata(self):
        def request(url, **kwargs):
            if "/data/" in url:
                self.assertEqual(kwargs["params"]["format"], "csvfile")
                return Response(text=CSV)
            return Response(payload=STRUCTURE)
        with patch("src.connection.swiss_fso.requests.get", side_effect=request):
            hit = discover("swiss_fso", "CH1.SUS,FLOW,1.0.0", members={"AREA": "CH", "FREQ": "Q"})[0]
            self.assertEqual(hit["parameters"]["key"], "Q.CH")
            result = download(**hit["parameters"])
            self.assertEqual(result["observations"], [{"date": "2023-01-01", "value": 1.0}, {"date": "2023-04-01", "value": 2.5}])
            metadata = get_metadata(**hit["parameters"], downloaded=result)
            self.assertEqual(metadata["last_value"], 2.5)
            self.assertEqual(metadata["evidence"]["dimensions"], {"FREQ": "Q", "AREA": "CH"})
            self.assertEqual(metadata["evidence"]["observation"]["TIME_PERIOD"], "2023-Q2")
        self.assertEqual(resolve_fields({"provider": "Swiss FSO"})["provider"], "swiss_fso")

    def test_rejects_mismatched_or_incomplete_selection(self):
        with patch.object(swiss_fso, "get_structure", return_value=STRUCTURE), patch.object(swiss_fso, "get_data", return_value=[{"FREQ": "Q", "AREA": "DE", "TIME_PERIOD": "2023-Q1", "OBS_VALUE": "1"}]):
            with self.assertRaises(ValueError):
                swiss_fso.single_series("CH1", "FLOW", "1.0.0", "Q.CH")
            with self.assertRaises(ValueError):
                swiss_fso.single_series("CH1", "FLOW", "1.0.0", "Q.")

    def test_wildcard_raw_request(self):
        with patch.object(swiss_fso.requests, "get", return_value=Response(text=CSV)) as request:
            swiss_fso.get_data("CH1", "FLOW", "1.0.0", "Q.", start_period="2023-Q1")
            self.assertTrue(request.call_args.args[0].endswith("/CH1,FLOW,1.0.0/Q."))
            self.assertEqual(request.call_args.kwargs["params"]["startPeriod"], "2023-Q1")

    def test_catalogue_search(self):
        with patch.object(swiss_fso.requests, "get", return_value=Response(payload=STRUCTURE)):
            self.assertEqual(swiss_fso.search_dataflows("example")[0]["agency"], "CH1.SUS")


if __name__ == "__main__":
    unittest.main()
