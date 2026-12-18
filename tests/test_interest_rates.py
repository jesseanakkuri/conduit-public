import json
import unittest
from datetime import date
from unittest.mock import patch

from src import interest_rates as rates
from src.connection import interest_rates as feeds
from src.connection.series import normalize_download
from src.database import open_registry


class InterestRates(unittest.TestCase):
    def setUp(self):
        self.db = open_registry(":memory:")
        self.addCleanup(self.db.close)
        self.catalog = {m["series_id"]: m for m in rates.definitions()}

    def test_selections(self):
        self.assertEqual(len(self.catalog), len(list(rates.definitions())))
        requests = set()
        for key, meta in self.catalog.items():
            rates.register(self.db, meta)
            saved = rates.get_record(self.db, key)
            request = json.dumps(saved["identifier_to_api"], sort_keys=True)
            self.assertNotIn(request, requests)
            requests.add(request)
            self.assertTrue(saved["definition"] and saved["methodology"])
            self.assertEqual(saved["unit"] == "index", saved["collection"] == "compounded_index")
        def names(collection):
            return {m["benchmark"] for m in self.catalog.values() if m["collection"] == collection}
        self.assertEqual(names("overnight"), {"SOFR", "EFFR", "CORRA", "AONIA", "TONA", "SONIA", "ESTR"})
        self.assertEqual(names("compounded_average"), {"SOFR_30D", "SOFR_90D", "SOFR_180D",
                                                     "ESTR_1W", "ESTR_1M", "ESTR_3M", "ESTR_6M", "ESTR_12M"})

    @patch("src.connection.japan_boj.requests.get")
    def test_boj_replay(self, get):
        series = dict(SERIES_CODE="STRDCLUCON", FREQUENCY="DAILY", UNIT="percent per annum",
                      VALUES=dict(SURVEY_DATES=[20220105, 20220104, 20220106], VALUES=[-0.01, 0, None]))
        payload = dict(STATUS=200, PARAMETER={"DB": "FM01"}, NEXTPOSITION=None, RESULTSET=[series])
        get.return_value.json.return_value = payload
        key = rates.register(self.db, self.catalog["JP.boj.overnight.TONA"])
        record = rates.refresh(self.db, key)
        self.assertEqual(record["last_value"], -0.01)
        self.assertEqual(record["last_date"], date(2022, 1, 5))
        self.assertEqual(get.call_args.kwargs["params"]["code"], "STRDCLUCON")
        payload["NEXTPOSITION"] = 1
        with self.assertRaises(ValueError):
            rates.refresh(self.db, key)
        payload["NEXTPOSITION"] = None
        series["UNIT"] = "index"
        with self.assertRaises(ValueError):
            rates.refresh(self.db, key)

    @patch.object(feeds, "standard_download")
    def test_call_target(self, download):
        download.return_value = normalize_download("bis", {}, [
            ("2024-03-20", -.1), ("2024-03-21", .05), ("2024-08-01", .25)])
        key = rates.register(self.db, self.catalog["JP.bis.administered.call_target"])
        rates.refresh(self.db, key)
        rows = self.db.execute("select value,lower_bound,upper_bound from interest_rate_observation order by date").fetchall()
        self.assertEqual(rows, [(None, 0., .1), (.25, None, None)])
        self.assertEqual(download.return_value["observations"][1]["value"], .05)

    @patch.object(feeds.bonds, "_fetch")
    def test_bank_of_england_shared_file(self, fetch):
        fetch.return_value = (b"DATE,IUDZOS2,IUDSOIA,IUDBEDR\n01 Jan 2020,,0.2,0.5\n"
                              b"02 Jan 2020,103.25,0.25,0.5\n")
        cache = {}
        for key, value in [("GB.boe.compounded_index.SONIA", 103.25), ("GB.boe.overnight.SONIA", .25)]:
            rates.register(self.db, self.catalog[key])
            self.assertEqual(rates.refresh(self.db, key, cache=cache)["last_value"], value)
        fetch.assert_called_once()

    def test_rba_range_and_missing(self):
        header = ["Series ID", "FIRMMCRID", "FIRMMCRTD"]
        history = feeds._f1(iter([header, [date(1990, 1, 25), 17.1, "17.00 to 17.50"]]))
        current = feeds._f1(iter([header + ["FIRMMCTRI"], ["04-Jan-2011", "N/A", "4.75"]]))
        self.assertIsNone(current["FIRMMCRID"][0][1])
        key = rates.register(self.db, self.catalog["AU.rba.administered.cash_target"])
        rates.refresh(self.db, key, cache={feeds.HIST: history, feeds.RBA: current})
        self.assertEqual(self.db.execute("select lower_bound,upper_bound from interest_rate_observation "
                                         "where value is null").fetchall(), [(17., 17.5)])
        with self.assertRaises(ValueError):
            feeds._f1(iter([header + ["FIRMMCRTD"]]))

    def test_revisions_and_omissions(self):
        m = self.catalog["US.fred.overnight.SOFR"]
        key = rates.register(self.db, m)
        def store(days, stamp="2024-01-08"):
            result = normalize_download("fred", {"series_id": "SOFR"}, days)
            result["downloaded_at"] = stamp + "T15:00:00+00:00"
            return rates.store_download(self.db, key, result)

        store([("2024-01-02", 1), ("2024-01-03", 2), ("2024-01-04", 3)])
        record = store([("2024-01-03", 0), ("2024-01-04", None), ("2024-01-09", 9)])
        self.assertEqual((record["last_date"], record["last_value"]), (date(2024, 1, 3), 0))
        self.assertEqual(store([("2024-01-04", 8)], "2024-01-07"), record)
        rates.register(self.db, dict(m, definition="replacement"))
        self.assertEqual(rates.get_record(self.db, key), record)
        with self.assertRaises(ValueError):
            store([("2024-01-04", 1)] * 2)
        with self.assertRaises(ValueError):
            rates.store_download(self.db, key, normalize_download("fred", {"series_id": "EFFR"}, [("2024-01-02", 2)]))
        self.assertEqual(self.db.execute("select value from interest_rate_observation order by date").fetchall(),
                         [(1,), (0,), (None,)])
