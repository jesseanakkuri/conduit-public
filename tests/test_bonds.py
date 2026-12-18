import io
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import openpyxl

from src import bonds
from src.connection import bonds as feeds
from src.database import open_registry


class BondTests(unittest.TestCase):
    def setUp(self):
        self.db = open_registry(":memory:")
        self.addCleanup(self.db.close)
        self.catalog = {m["series_id"]: m for m in bonds.definitions()}

    def test_long_curves(self):
        expected = {"Canada": [15, 20, 25, 30], "Germany": [15, 20, 25, 30],
                    "France": [15, 20, 25, 30], "United States": [20, 30],
                    "Japan": [15, 20, 25, 30, 40], "United Kingdom": [15, 20, 25, 30, 35, 40]}
        long = [m for m in self.catalog.values()
                if m["tenor"].endswith("Y") and int(m["tenor"][:-1]) > 10]
        self.assertCountEqual([(m["geography"], m["tenor"]) for m in long],
                              [(country, f"{y}Y") for country, years in expected.items() for y in years])
        for m in long:
            base = self.catalog[m["series_id"].rsplit(".", 1)[0] + ".10Y"]
            for field in ("provider", "yield_type", "compounding", "maturity_convention", "unit"):
                self.assertEqual(m[field], base[field])
        with patch.object(feeds, "_fetch", return_value=b"Date,ZC3000YR\n2026-01-02,0.042"):
            key = bonds.register(self.db, self.catalog["CA.boc_zero.curve.30Y"])
            self.assertAlmostEqual(bonds.refresh(self.db, key)["last_value"], 4.2)

    def test_metadata(self):
        self.assertEqual(len(self.catalog), len(list(bonds.definitions())))
        requests = set()
        for key, m in self.catalog.items():
            self.assertEqual(key, bonds.register(self.db, m))
            record = bonds.get_record(self.db, key)
            self.assertTrue(record["definition"] and record["methodology"])
            selection = tuple(sorted(record["identifier_to_api"].items()))
            self.assertNotIn(selection, requests)
            requests.add(selection)
        for term in ("3M", "6M"):
            m = self.catalog["U2.ecb.curve." + term]
            self.assertEqual((m["geography"], m["proxy_for"]), ("Euro area", "Germany"))
            self.assertTrue(m["identifier_to_api"]["key"].endswith("SR_" + term))

    @patch.object(feeds, "_fetch")
    def test_saved_request_and_history(self, fetch):
        m = self.catalog["CA.boc_zero.curve.3M"]
        key = bonds.register(self.db, m)
        fetch.return_value = b"Date, ZC025YR, ZC050YR\n2024-01-03, .04, .05\n2024-01-01, .02, na"
        cache = {}
        self.assertEqual(bonds.refresh(self.db, key, cache=cache)["last_value"], 4)
        related = bonds.register(self.db, self.catalog["CA.boc_zero.curve.6M"])
        self.assertEqual(bonds.refresh(self.db, related, cache=cache)["last_value"], 5)
        fetch.assert_called_once()
        fetch.return_value = b"Date,ZC025YR\n2024-01-02,.03\n2024-01-03,na"
        record = bonds.refresh(self.db, key)
        self.assertEqual((str(record["last_date"]), record["last_value"]), ("2024-01-02", 3))
        self.assertEqual(self.db.execute("select value from bond_observation where series_id=? order by date",
                                         [key]).fetchall(), [(2,), (3,), (None,)])
        bonds.register(self.db, dict(m, definition="different"))
        self.assertEqual(bonds.get_record(self.db, key)["definition"], m["definition"])
        result = feeds.download(**record["identifier_to_api"])
        result["downloaded_at"] = "2001-01-01T00:00:00+00:00"
        result["observations"][0]["value"] = 77
        self.assertEqual(bonds.store_download(self.db, key, result)["last_value"], 3)
        with self.assertRaises(ValueError):
            bonds.store_download(self.db, related, result)
        result["observations"] *= 2
        with self.assertRaises(ValueError):
            bonds.store_download(self.db, key, result)

    @patch.object(feeds, "_fetch")
    def test_source_layouts(self, fetch):
        fetch.return_value = b';BBSIS.id;flags\n2025-01-02;-0,03;\n2025-01-03;.;'
        rows = feeds.download("bundesbank", key="id")["observations"]
        self.assertEqual([r["value"] for r in rows], [-.03, None])
        with self.assertRaises(ValueError):
            feeds.download("bundesbank", key="other")
        fetch.return_value = "Code série :;tec\nSource :;Bank\n2024-02-01;2,75".encode()
        self.assertEqual(feeds.download("bdf", key="tec")["observations"][0]["value"], 2.75)
        fetch.side_effect = ["Date,1Y\n2025/3/4,1.2\n ※note,".encode("cp932"),
                             b"Date,1Y\n2025/3/3,-\n2025/3/4,1.1"]
        rows = feeds.download("mof", key="1Y")["observations"]
        self.assertEqual([r["value"] for r in rows], [None, 1.2])
        fetch.side_effect = None
        for raw in (b"Date,a,a\n2024-01-01,.01,.02", b"Date,a\n2024-01-01,nan",
                    b"Date,a\n2024-01-01,.01\n2024-01-01,.02", b"html error"):
            fetch.return_value = raw
            with self.assertRaises(ValueError):
                feeds.download("boc_zero", key="a")

    @patch.object(feeds, "_fetch")
    def test_gilt_spot_sheet(self, fetch):
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "4. nominal spot curve"
        for row in [["title"], [""], ["Maturity"], ["years:", .5, 1], [""], ["2025-02-04", None, 3]]:
            sheet.append(row)
        buf, archive = io.BytesIO(), io.BytesIO()
        book.save(buf)
        with ZipFile(archive, "w") as z:
            z.writestr("daily.xlsx", buf.getvalue())
        fetch.return_value = archive.getvalue()
        self.assertEqual(feeds.download("boe", key="1.0")["observations"][0]["value"], 3)

    def test_reports(self):
        url = "https://www.aft.gouv.fr/en/example"
        report = """BTF 3 month | BTF 6 month | BTF 6 month
Auction date | 02/04/2026 | 02/04/2026 | 02/04/2026
Issue | 14 weeks | 19 weeks | 25 weeks
Weighted average rate | 2.0% | 2.1% | 2.2%"""
        key = bonds.register(self.db, self.catalog["FR.aft.bill_auction.6M"])
        self.assertEqual(bonds.refresh(self.db, key, reports={url: report})["last_value"], 2.2)
        with self.assertRaises(ValueError):
            bonds.refresh(self.db, key, reports={url: report.replace("19 weeks", "27 weeks")})
        uk = "FOR WEEK ENDING 04 DECEMBER 2026\n3 Months Treasury Bill\nAverage Yield 4.12"
        key = bonds.register(self.db, self.catalog["GB.dmo.bill_auction.3M"])
        self.assertEqual(bonds.refresh(self.db, key, reports={"https://www.dmo.gov.uk/example": uk})["last_value"], 4.12)
