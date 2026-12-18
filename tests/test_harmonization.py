import unittest
from unittest.mock import patch

from config.harmonization import harmonize_metadata, resolve_fields
from src import bonds, interest_rates as rates
from src.database import open_registry, register, update_descriptors
from src.harmonize_registry import harmonize_registry
from src.metadata_review import review_packets


class HarmonizationTests(unittest.TestCase):
    def setUp(self):
        self.db = open_registry(":memory:")
        self.addCleanup(self.db.close)
        self.bond = next(m for m in bonds.definitions() if m["series_id"] == "U2.ecb.curve.3M")
        self.rate = next(m for m in rates.definitions() if m["series_id"] == "US.fred.overnight.SOFR")

    def test_aliases_do_not_change_replay_or_input(self):
        raw = dict(self.bond, geography="U2", proxy_for="DE", provider="European Central Bank",
                   frequency="DAY", currency="euro", tenor="3 months", unit="% p.a.",
                   yield_type="zero coupon spot", market="SECONDARY")
        saved = bonds.get_record(self.db, bonds.register(self.db, raw))
        self.assertEqual(raw["geography"], "U2")
        for field in raw:
            self.assertEqual(saved[field], self.bond[field])
        self.assertEqual(saved["proxy_for"], "Germany")
        self.assertEqual(saved["provider"], "ecb")
        raw = dict(self.rate, geography="USA", day_count_convention="Actual/360",
                   provider="Federal Reserve Bank of New York", tenor="overnight",
                   rate_construction="volume weighted median", collateral_type="U.S. Treasuries")
        saved = rates.get_record(self.db, rates.register(self.db, raw))
        self.assertEqual(saved["provider"], "nyfed")
        self.assertEqual(saved["identifier_to_api"]["agency"], "fred")
        self.assertEqual(saved["day_count_convention"], "ACT/360")
        self.assertEqual(saved["tenor"], "ON")
        self.assertEqual(saved["rate_construction"], "volume_weighted_median")
        self.assertEqual(saved["collateral_type"], "US Treasuries")
        self.assertEqual(resolve_fields({"geography": "XM"})["geography"], "Euro area")

    def test_scope_and_unknown_values(self):
        for module, record, field in [(bonds, self.bond, "yield_type"), (rates, self.rate, "compounding")]:
            with self.assertRaisesRegex(ValueError, field):
                module.register(self.db, {**record, field: "unknown"})
            with self.assertRaises(KeyError):
                module.get_record(self.db, record["series_id"])
        with self.assertRaisesRegex(ValueError, "bond_collection"):
            harmonize_metadata("bond", dict(self.bond, collection="overnight"))
        sid = register(self.db, {"series_id": "TEST", "name_from_provider": "Example",
                       "identifier_to_api": {"agency": "fred", "series_id": "TEST"}, "evidence": {}})
        with self.assertRaisesRegex(ValueError, "Unknown descriptors"):
            update_descriptors(self.db, sid, {"tenor": "3M"})
        self.assertNotIn("tenor", review_packets(self.db, sid)[0]["missing_fields"])

    def test_legacy_migration_atomic_idempotent_and_replayable(self):
        bid = bonds.register(self.db, self.bond)
        rid = rates.register(self.db, self.rate)
        self.db.execute("UPDATE bond_metadata SET geography='U2', proxy_for='DE'")
        self.db.execute("UPDATE interest_rate_metadata SET geography='US', tenor='invalid'")
        self.db.execute("INSERT INTO bond_observation VALUES (?, '2024-01-01', 3, 'test')", [bid])
        with self.assertRaisesRegex(ValueError, "tenor"):
            harmonize_registry(self.db, apply=True)
        self.assertEqual(bonds.get_record(self.db, bid)["geography"], "U2")
        self.db.execute("UPDATE interest_rate_metadata SET tenor='overnight'")
        audit = harmonize_registry(self.db)
        self.assertEqual(audit["bond_metadata"][1], 1)
        self.assertEqual(bonds.get_record(self.db, bid)["geography"], "U2")
        self.assertEqual(audit, harmonize_registry(self.db, apply=True))
        self.assertFalse(any(n for _, n, _ in harmonize_registry(self.db, apply=True).values()))
        for module, key, expected in [(bonds, bid, self.bond), (rates, rid, self.rate)]:
            record = module.get_record(self.db, key)
            self.assertEqual(record["geography"], expected["geography"])
            params = expected["identifier_to_api"]
            result = dict(parameters=params, downloaded_at="2026-01-02T00:00:00+00:00",
                          observations=[dict(date="2026-01-01", value=1.5)])
            with patch.object(module.feeds, "download", return_value=result) as download:
                self.assertEqual(module.refresh(self.db, key)["last_value"], 1.5)
                request = {k: v for k, v in download.call_args.kwargs.items() if k not in ("reports", "cache")}
                self.assertEqual(request, params)
        self.assertEqual(self.db.execute("SELECT value,source_url FROM bond_observation ORDER BY date LIMIT 1").fetchone(), (3, "test"))
