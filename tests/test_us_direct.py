import io
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

from src import bonds, database, interest_rates, phase1
from src.connection import series
from src.connection import us_direct as us


def archive(name, text):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as f:
        f.writestr(name, text)
    return buf.getvalue()


class DirectTests(unittest.TestCase):
    def test_macro_replay(self):
        with database.open_registry(":memory:") as db:
            for agency, query, key, feed in [
                ("bea", "GDP", "A191RC", "BEA Q"),
                ("bls", "UNRATE", "LNS14000000", "BLS"),
                ("fed", "IPMAN", "GMF", "Fed G17"),
            ]:
                hit = series.discover(agency, query)[0]["parameters"]
                self.assertEqual(hit, {"agency": agency, "key": key})
                with patch.object(
                    us, "release", return_value={key: {date(2020, 1, 1): 5}}
                ) as request:
                    data = series.download(**hit)
                    metadata = series.get_metadata(downloaded=data, **hit)
                    self.assertEqual(metadata["last_value"], 5)
                    self.assertTrue(
                        metadata["evidence"]["source_url"].startswith("https://")
                    )
                    sid = database.register(db, metadata)
                    self.assertEqual(database.refresh(db, sid)["last_value"], 5)
                    request.assert_called_with(feed)

    def test_nipa(self):
        data = b'%SeriesCode,Period,Value\nA191RC,2024Q2,"12,400"\nA191RD,2024Q2,112.5\nW326RC,2024Q2,500\nB456RC,2024Q2,250\n'
        values = us.nipa(data, {"A191RC", "A191RD", "W326RC+B456RC"}, "Q")
        self.assertEqual(
            [
                values[k][date(2024, 4, 1)]
                for k in ("A191RC", "A191RD", "W326RC+B456RC")
            ],
            [12.4, 112.5, 0.75],
        )
        with self.assertRaises(ValueError):
            us.nipa(data, {"A191RC"}, "M")
        with self.assertRaises(ValueError):
            us.nipa(data + b"A191RC,2024Q2,88\n", {"A191RC"}, "Q")
        self.assertEqual(
            us.nipa(b"%SeriesCode,Period,Value\nDPCERG,2024M02,99\n", {"DPCERG"}, "M")[
                "DPCERG"
            ],
            {date(2024, 2, 1): 99},
        )

    def test_bls_resume(self):
        def reply(year):
            row = {"year": str(year), "period": "M01", "value": "4.5"}
            return Mock(
                json=Mock(
                    return_value={
                        "status": "REQUEST_SUCCEEDED",
                        "Results": {
                            "series": [
                                {
                                    "seriesID": "LNS14000000",
                                    "data": [row, dict(row, period="M13")],
                                }
                            ]
                        },
                    }
                )
            )

        with TemporaryDirectory() as tmp, patch.object(us.requests, "post") as post:
            post.side_effect = [
                reply(1913),
                Mock(json=Mock(return_value={"status": "REQUEST_FAILED"})),
            ]
            with self.assertRaises(ValueError):
                us.bls({"LNS14000000"}, 1923, Path(tmp))
            post.side_effect = [reply(1923)]
            result = us.bls({"LNS14000000"}, 1923, Path(tmp))
            self.assertEqual(len(result["LNS14000000"]), 2)
            self.assertEqual(post.call_count, 3)

    def test_fed_xml(self):
        payload = archive(
            "H15_data.xml",
            '<Data xmlns="urn:fed"><Series SERIES_NAME="test"><Obs OBS_STATUS="A" TIME_PERIOD="2020-01-01" OBS_VALUE="1.2"/><Obs OBS_STATUS="ND"/></Series></Data>',
        )
        self.assertEqual(
            us.fed_xml(payload, {"test"}, "H15_data.xml")["test"],
            {date(2020, 1, 1): 1.2},
        )

    def test_targets(self):
        def block(year, day, v):
            return f"<h4>{year}</h4><table><tr><td>{day}</td><td>0</td><td>0</td><td>{v}</td></tr></table>"

        data = block(2008, "December 16", "0-0.25") + block(2009, "March 2", "0.5-0.75")
        values = us.targets(data.encode(), date(2009, 3, 3))
        self.assertEqual(values["target_upper"][date(2009, 3, 1)], 0.25)
        self.assertEqual(values["target_lower"][date(2009, 3, 3)], 0.5)
        with self.assertRaises(ValueError):
            us.targets(b"", date(2026, 1, 1))

    def test_g17_z1(self):
        self.assertEqual(
            us.production(b'"GMF" 2008 1.1 1.2', {"GMF"})["GMF"][date(2008, 2, 1)], 1.2
        )
        self.assertEqual(
            us.savings(archive("csv/S1P_t.csv", "date,FA156007016.Q\n2020:Q4,3.8\n"))[
                "FA156007016.Q"
            ],
            {date(2020, 10, 1): 3.8},
        )
        with self.assertRaises(ValueError):
            us.production(b'"GMF" 2008 nan', {"GMF"})

    def test_routes(self):
        routes = list(phase1.mapping())
        self.assertEqual(len({r[1] for r in routes}), 62)
        self.assertEqual(sum(new.startswith("bis:") for _, new, *_ in routes), 3)
        self.assertEqual(
            sum(spec["review"] == "match" for spec in us.ROUTES.values()), 55
        )
        with database.open_registry(":memory:") as db:
            for catalog, count in ((bonds, 15), (interest_rates, 3)):
                selected = list(catalog.direct_definitions())
                self.assertEqual(len(selected), count)
                for m in selected:
                    sid = catalog.register(db, m)
                    key = m["identifier_to_api"]["key"]
                    self.assertNotIn("fred", sid.lower())
                    with patch.object(
                        us, "release", return_value={key: {date(2022, 1, 3): 2}}
                    ):
                        self.assertEqual(catalog.refresh(db, sid)["last_value"], 2)

    def test_preserves_existing_destination(self):
        with TemporaryDirectory() as tmp, self.assertRaises(FileExistsError):
            phase1.build("absent", tmp)
