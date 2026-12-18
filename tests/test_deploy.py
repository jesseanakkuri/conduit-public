from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import duckdb

from src.deploy import deploy


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name).resolve() / "metadata.duckdb"
        self.directory = Path(temp.name).resolve() / "deployment"
        self.latest = self.directory / self.source.name
        with duckdb.connect(str(self.source)) as db:
            db.execute("CREATE TABLE sample AS SELECT 1 AS value")

    def test_client_stays_on_snapshot_during_write_and_republish(self):
        first = deploy(self.source, self.directory)
        with duckdb.connect(str(self.latest), read_only=True) as client:
            with duckdb.connect(str(self.source)) as writer:
                writer.execute("INSERT INTO sample VALUES (2)")
                self.assertEqual(client.execute("FROM sample").fetchall(), [(1,)])
                with self.assertRaises(duckdb.Error):
                    deploy(self.source, self.directory)
                self.assertEqual(self.latest.resolve(), first)
            second = deploy(self.source, self.directory)
            self.assertEqual(client.execute("FROM sample").fetchall(), [(1,)])
        self.assertEqual(self.latest.resolve(), second)
        self.assertTrue(first.exists())
        with duckdb.connect(str(self.latest), read_only=True) as client:
            self.assertEqual(client.execute("SELECT count(*) FROM sample").fetchone(), (2,))

    def test_failed_copy_preserves_publication(self):
        first = deploy(self.source, self.directory)
        with patch("src.deploy.shutil.copyfile", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                deploy(self.source, self.directory)
        self.assertEqual(self.latest.resolve(), first)
        self.assertEqual(set(self.directory.iterdir()), {first, self.latest})

    def test_empty_series_are_filtered_only_in_the_copy(self):
        with duckdb.connect(str(self.source)) as db:
            db.execute("""
                CREATE TABLE series_metadata (series_id VARCHAR PRIMARY KEY);
                CREATE TABLE observations (
                    series_id VARCHAR REFERENCES series_metadata(series_id), value DOUBLE
                );
                INSERT INTO series_metadata VALUES ('empty'), ('nulls'), ('mixed');
                INSERT INTO observations VALUES ('nulls', NULL), ('mixed', NULL), ('mixed', 0);
                CREATE TABLE interest_rate_metadata (series_id VARCHAR PRIMARY KEY);
                CREATE TABLE interest_rate_observation (
                    series_id VARCHAR, value DOUBLE, lower_bound DOUBLE, upper_bound DOUBLE
                );
                INSERT INTO interest_rate_metadata VALUES ('range'), ('empty');
                INSERT INTO interest_rate_observation VALUES ('range', NULL, 0, 0.25);
            """)
        first = deploy(self.source, self.directory)
        with duckdb.connect(str(first), read_only=True) as db:
            self.assertEqual(db.execute("FROM series_metadata").fetchall(), [('mixed',)])
            self.assertEqual(db.execute("FROM observations ORDER BY value").fetchall(),
                             [('mixed', 0), ('mixed', None)])
            self.assertEqual(db.execute("FROM interest_rate_metadata").fetchall(), [('range',)])
        with duckdb.connect(str(self.source)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM series_metadata").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT count(*) FROM observations").fetchone(), (3,))
            db.execute("INSERT INTO observations VALUES ('nulls', 42)")
        second = deploy(self.source, self.directory)
        with duckdb.connect(str(second), read_only=True) as db:
            self.assertEqual(db.execute("FROM series_metadata ORDER BY series_id").fetchall(),
                             [('mixed',), ('nulls',)])

    def test_filter_error_preserves_publication(self):
        first = deploy(self.source, self.directory)
        with patch("src.deploy._exclude_empty_series", side_effect=RuntimeError("filter failed")):
            with self.assertRaises(RuntimeError):
                deploy(self.source, self.directory)
        self.assertEqual(self.latest.resolve(), first)
        self.assertEqual(set(self.directory.iterdir()), {first, self.latest})

    def test_held_series_stays_private(self):
        key = "oecd:public:OECD.ECO.MPD,DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES,1.0:CAN.Q.HPI.IX"
        with duckdb.connect(str(self.source)) as db:
            db.execute("create table series_metadata(series_id varchar primary key)")
            db.execute("create table observations(series_id varchar references series_metadata(series_id), value double)")
            db.execute("insert into series_metadata values (?)", [key])
            db.execute("insert into observations values (?,42)", [key])
        snapshot = deploy(self.source, self.directory)
        for path, count in [(self.source, 1), (snapshot, 0)]:
            with duckdb.connect(str(path), read_only=True) as db:
                for table in ("series_metadata", "observations"):
                    self.assertEqual(db.sql(f"select count(*) from {table}").fetchall(), [(count,)])
