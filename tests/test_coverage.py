import csv
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src import bonds, interest_rates
from src.coverage_dashboard import render
from src.coverage_report import build_report, generate
from src.database import open_registry


AS_OF = date(2026, 12, 12)


def general(db):
    db.execute("""
        INSERT INTO series_metadata
            (series_id, provider, name_from_provider, concept, geography, frequency,
             identifier_to_api, metadata_evidence)
        VALUES ('test', 'imf', 'Sample', 'gross domestic product', 'Japan', 'annual',
                '{}', '{"provider":{"latest_actual_year":2025}}')
    """)
    db.execute("""
        INSERT INTO observations VALUES
        ('test','2005-01-01',1), ('test','2025-01-01',2), ('test','2026-01-01',3),
        ('test','2031-01-01',4), ('test','2032-01-01',NULL)
    """)


class CoverageTests(unittest.TestCase):
    def test_actual_cutoff_score_and_empty_categories(self):
        with open_registry(":memory:") as db:
            general(db)
            tables = build_report(db, AS_OF)
            series = tables["Series"][1]
            self.assertEqual((series.points, series.last.year, series.stored.year), (2, 2025, 2031))
            self.assertEqual(tables["Detail"][1][-4:], [35, 25, 4, 25])
            self.assertEqual(tables["Ranking"][1][2], 89)
            self.assertEqual(tables["Detail"][2][2:5], [0, 0, 0])
            earlier = build_report(db, date(2000, 1, 1))
            self.assertEqual(earlier["Ranking"][1][4:7], [1, 0, 0])

    def test_specialized_series_and_region(self):
        with open_registry(":memory:") as db:
            target = next(d for d in interest_rates.definitions()
                          if d["series_id"] == "JP.bis.administered.call_target")
            key = interest_rates.register(db, target)
            db.execute("""
                INSERT INTO interest_rate_observation (series_id, date, lower_bound, upper_bound)
                VALUES (?, '2024-03-21', 0, 0.1)
            """, [key])
            proxy = next(d for d in bonds.definitions() if d["geography"] == "Euro area")
            key = bonds.register(db, proxy)
            db.execute("INSERT INTO bond_observation VALUES (?, '2026-12-11', 2, NULL)", [key])
            tables = build_report(db, AS_OF)
            self.assertEqual(tables["Ranking"][2][:2], ["—", "Euro area"])
            rate, bond = tables["Series"][1:]
            self.assertEqual((rate.points, rate.freshness), (1, 0))
            self.assertEqual((bond.category, bond.freshness), ("Government yields", 25))

    def test_rebuild_same_path_and_preserve_on_bad_mapping(self):
        with TemporaryDirectory() as folder:
            db_path = Path(folder) / "test.duckdb"
            output = Path(folder) / "report"
            with open_registry(db_path) as db:
                general(db)
            generate(db_path, output, AS_OF, render)
            page = output / "Coverage.html"
            original = page.read_text()
            with open_registry(db_path) as db:
                db.execute("INSERT INTO observations VALUES ('test', '2000-01-01', 0)")
            generate(db_path, output, AS_OF, render)
            self.assertNotEqual(original, page.read_text())
            self.assertIn("2000-01-01", page.read_text())
            with (output / "Series.csv").open(encoding="utf-8-sig") as stream:
                self.assertEqual(next(csv.DictReader(stream))["Points"], "3")
            saved = {f: f.read_bytes() for f in output.iterdir()}
            with open_registry(db_path) as db:
                db.execute("UPDATE series_metadata SET concept='new concept'")
            with self.assertRaisesRegex(ValueError, "new concept"):
                generate(db_path, output, AS_OF, render)
            self.assertEqual(saved, {f: f.read_bytes() for f in output.iterdir()})
