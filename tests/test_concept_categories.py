import unittest

from src.concept_categories import category_for, mapping_rows
from src.database import open_registry
from src import bonds, interest_rates


class ConceptCategoryTests(unittest.TestCase):
    def test_lookup(self):
        self.assertEqual(category_for("GDP"), "National accounts")
        self.assertEqual(category_for("consumer price index"), "Prices")
        with self.assertRaises(ValueError):
            category_for("unrecognized concept")

    def test_catalogs_and_counts(self):
        with open_registry(":memory:") as db:
            for catalog in (bonds, interest_rates):
                catalog.register(db, next(catalog.definitions()))
            db.execute("""
                INSERT INTO series_metadata
                    (series_id, provider, name_from_provider, concept, identifier_to_api, metadata_evidence)
                VALUES ('A','fred','A','gross domestic product','{}','{}'),
                       ('B','fred','B','gross domestic product','{}','{}')
            """)
            rows = mapping_rows(db)
            self.assertIn(("gross domestic product", "National accounts", "series", 2), rows)
            self.assertIn(("consumer price index", "Prices", "series", 0), rows)
            self.assertEqual({category for _, category, _, n in rows if n},
                             {"National accounts", "Government yields", "Interest rates"})
            self.assertEqual(sum(r[3] for r in rows), 4)
            db.execute("UPDATE series_metadata SET concept='unclassified' WHERE series_id='A'")
            with self.assertRaisesRegex(ValueError, "unclassified"):
                mapping_rows(db)
