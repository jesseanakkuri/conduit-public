import unittest
from unittest.mock import patch

from src.connection import australia_abs, destatis_de, pxweb, statbel_be, stats_nz
from src.database import open_registry, register, store_download


class PricesLabourTests(unittest.TestCase):
    def test_period_labels(self):
        self.assertEqual(australia_abs.period_date("2025-S2"), "2025-07-01")
        self.assertEqual(pxweb.period_date("1996 November"), "1996-11-01")
        self.assertEqual(statbel_be.period_date("October 2026 (prel.)"), ("2026-10-01", "monthly"))
        self.assertEqual(statbel_be.period_date("3rd quarter 2024"), ("2024-07-01", "quarterly"))

    def test_year_is_redundant_only_when_consistent(self):
        rows = [{"Year": "2024", "Month": "December 2024", "Index": 99},
                {"Year": "2025", "Month": "January 2025", "Index": 100}]
        with patch.object(statbel_be, "get_facts", return_value=rows), patch.object(statbel_be, "get_view", return_value={}):
            args = ("208b69bd-05c5-4947-b7f9-2d2300f517b8", "Month", "Index", {})
            self.assertEqual(len(statbel_be.selection(*args)[3]), 2)
            rows[1]["Year"] = "2026"
            with self.assertRaises(ValueError):
                statbel_be.selection(*args)

    def test_german_monthly_selection(self):
        csv = (";;2025;2025\n;;Months;Months\n;;January;February\n"
               "Goods;Index;98;99\nServices;Index;100;101\n")
        with patch.object(destatis_de, "_request", return_value={"Object": {"Content": csv}}):
            with self.assertRaises(ValueError):
                destatis_de.get_timeseries("TEST")
            self.assertEqual(destatis_de.get_timeseries("TEST", row_labels=["Services", "Index"]),
                             [("2025-01-01", 100), ("2025-02-01", 101)])

    def test_annual_income_period_labels(self):
        dim = {"id": "PERIOD_INC_INC_001", "codes": {"202506": "2025"}}
        info = {"id": "INC_INC_001", "dimensions": [dim]}
        self.assertEqual(stats_nz._year_dimension(info), dim)
        dim["codes"]["202506"] = "2024"
        self.assertIsNone(stats_nz._year_dimension(info))

    def test_download_mismatch(self):
        with open_registry(":memory:") as db:
            sid = register(db, {"series_id": "TEST", "name_from_provider": "Test",
                                "identifier_to_api": {"agency": "fred", "series_id": "TEST"},
                                "evidence": {}})
            with self.assertRaisesRegex(ValueError, "parameters"):
                store_download(db, sid, {"parameters": {"agency": "fred", "series_id": "OTHER"}})
