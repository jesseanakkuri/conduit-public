import io
import json
import unittest
from datetime import date
from unittest.mock import patch
from zipfile import ZipFile
from openpyxl import Workbook

from src import interest_rates
from src.connection import publishers as p
from src.connection.series import discover, download, get_metadata
from src.connection.us_direct import ROUTES as FIRST


class PhaseTwo(unittest.TestCase):
    def test_inventory(self):
        self.assertFalse(FIRST.keys() & p.ROUTES.keys())
        self.assertEqual(len(FIRST) + len(p.ROUTES), 101)
        self.assertEqual(len(p.INDEX), 36)
        self.assertEqual(len(list(interest_rates.phase2_definitions())), 7)
        for (agency, key), s in p.INDEX.items():
            if agency == "nyfed":
                continue
            (hit,) = discover(agency, s["code"])
            meta = get_metadata(**hit["parameters"])
            self.assertEqual(meta["identifier_to_api"], hit["parameters"])
            self.assertEqual(hit["parameters"]["publisher_key"], key)

    @patch("src.connection.publishers.requests.get")
    def test_census(self, get):
        book = Workbook()
        sheet = book.active
        sheet.title = "2020"
        sheet.append([None, "Retail sales, total", 10])
        sheet.append([None, "ADJUSTED"])
        sheet.append([None, "Retail sales, total", 11, None, 12])
        data = io.BytesIO()
        book.save(data)
        get.return_value.content = data.getvalue()
        params = discover("census", "RSXFS")[0]["parameters"]
        self.assertEqual(
            download(**params)["observations"],
            [{"date": "2020-01-01", "value": 11}, {"date": "2020-03-01", "value": 12}],
        )
        self.assertIn("census.gov", get.call_args.args[0])

    def test_world_bank(self):
        data = io.BytesIO()
        with ZipFile(data, "w") as z:
            z.writestr(
                "API_test.csv",
                "\n" * 4
                + "Country Code,Indicator Code,2020,2021\nUSA,SL.EMP.TOTL.SP.ZS,45,50\nHKG,SL.EMP.TOTL.SP.ZS,60,\n",
            )
        self.assertEqual(p.macro("wb3", data.getvalue(), ""), {date(2020, 1, 1): 60})

    def test_imf(self):
        raw = b'<Series COUNTRY="USA" INDICATOR="P51G" PRICE_TYPE="Q" S_ADJUSTMENT="SA" TYPE_OF_TRANSFORMATION="XDC" FREQUENCY="Q"><Obs TIME_PERIOD="2020-Q3" OBS_VALUE="12000000"/></Series>'
        self.assertEqual(p.macro("imf2", raw, ""), {date(2020, 7, 1): 12})

    def test_oecd(self):
        head = b"DATAFLOW,REF_AREA,FREQ,TIME_PERIOD,OBS_VALUE,UNIT_MULT\n"
        row = b"test,NZL,Q,2020-Q1,10,3\n"
        self.assertEqual(p.macro("lf", head + row, "NZL.Q"), {date(2020, 1, 1): 10000})
        for bad in [head + row * 2, head + row.replace(b"10", b"nan"), b"invalid"]:
            with self.assertRaises(ValueError):
                p.macro("lf", bad, "NZL.Q")

    def test_repo(self):
        def read(feed):
            return json.dumps(
                {
                    "repo": {
                        "operations": [
                            dict(
                                operationType="Reverse Repo",
                                term="Overnight",
                                operationDate="2021-10-01",
                                details=[
                                    dict(securityType="Treasury", percentOfferingRate=v)
                                ],
                            )
                            for v in values
                        ]
                    }
                }
            )

        values = [1, 1]
        self.assertEqual(p.rates("Reverse Repo", read), {date(2021, 10, 1): 1})
        values.append(2)
        with self.assertRaises(ValueError):
            p.rates("Reverse Repo", read)

    def test_rate(self):
        cache = {
            "ny": b'{"refRates":[{"type":"SOFR","effectiveDate":"2025-01-02","percentRate":4.3}]}'
        }
        self.assertEqual(
            p.observations("nyfed", "SOFR.percentRate", cache=cache),
            [(date(2025, 1, 2), 4.3)],
        )
        with self.assertRaises(ValueError):
            p.observations(
                "nyfed", "SOFR.percentRate", cache={"ny": b'{"refRates":[]}'}
            )
