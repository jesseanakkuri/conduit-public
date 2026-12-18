import unittest
from unittest.mock import patch

from src.connection import seco_ch
from src.connection.series import discover, download, get_metadata
from config.harmonization import resolve_fields

METADATA = {"labels": {"structure": {"gdp": {"en": "Gross domestic product"}},
                       "type": {"real": {"en": "Real"}, "nom": {"en": "Nominal"}},
                       "seas_adj": {"cssa": {"en": "Seasonally, calendar and sports event adjusted"}}},
            "units": {"type": {"real": {"en": "Million Swiss francs, chain-linked volumes, reference year 2020"}}},
            "updated_utc": "2026-11-25"}
CSV = ("structure,type,seas_adj,date,value\n"
       "gdp,real,cssa,2026-04-01,200.5\n"
       "gdp,real,cssa,2026-01-01,190\n"
       "gdp,nom,cssa,2026-01-01,210\n")

class Response:
    def __init__(self, extension):
        self.text = CSV if extension == "csv" else ""
    def json(self):
        return METADATA
    def raise_for_status(self):
        pass

class SECOTests(unittest.TestCase):
    def test_discovery_download_and_metadata(self):
        with patch.object(seco_ch.requests, "get", side_effect=lambda url, **kw: Response(url.rsplit('.', 1)[-1])):
            hits = discover("seco", "gross domestic product real", members={"seas_adj": "cssa"})
            self.assertEqual(len(hits), 1)
            result = download(**hits[0]["parameters"])
            self.assertEqual(result["observations"], [{"date": "2026-01-01", "value": 190.0}, {"date": "2026-04-01", "value": 200.5}])
            metadata = get_metadata(**hits[0]["parameters"], downloaded=result)
            self.assertEqual((metadata["unit"], metadata["scalar_unit"], metadata["last_value"]), ("CHF", 1000000, 200.5))
            self.assertIn("sports event", metadata["evidence"]["labels"]["seas_adj"]["en"])
            self.assertEqual(resolve_fields({"provider": "seco", "geography": metadata["geography"], "unit": metadata["unit"]})["unit"], "CHF")

    def test_invalid_or_duplicate_series(self):
        with patch.object(seco_ch, "_request", return_value=Response("csv")):
            with self.assertRaises(ValueError):
                seco_ch.get_timeseries("gdp", "real", "na")
            with self.assertRaises(ValueError):
                list(seco_ch.search_timeseries("gdp", {"bad": "x"}))
        duplicate = CSV + "gdp,real,cssa,2026-01-01,191\n"
        with patch.object(seco_ch, "_request") as req:
            req.return_value.text = duplicate
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                seco_ch.get_timeseries("gdp", "real", "cssa")

if __name__ == "__main__":
    unittest.main()
