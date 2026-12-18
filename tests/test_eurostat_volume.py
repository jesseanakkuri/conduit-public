import unittest

from src.connection.eurostat_volume import chain
from src.connection.series import discover


class AnnualOverlapTests(unittest.TestCase):
    def test_reference_and_both_link_directions(self):
        current = {}
        previous = {}
        for year, cp, pyp in [(2019, 50, 25), (2020, 100, 80), (2021, 150, 120)]:
            for month in (1, 4, 7, 10):
                day = f"{year}-{month:02d}-01"
                current[day] = cp
                previous[day] = pyp
        result = chain(current, previous)
        self.assertEqual(result["2019-01-01"], 62.5)
        self.assertEqual(result["2020-01-01"], 100)
        self.assertEqual(result["2021-01-01"], 120)
        del previous["2020-04-01"]
        with self.assertRaises(ValueError):
            chain(current, previous)

    def test_discovery_labels_calculations(self):
        hit, = discover("eurostat_derived", "final domestic demand", members={"geo": "AT"})
        self.assertIn("Derived", hit["title"])
        self.assertEqual(hit["parameters"]["geo"], "AT")
