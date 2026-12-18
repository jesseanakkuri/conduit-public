import unittest

from src.connection.derived_accounts import calculate, clean, volumes
from src.connection.series import discover


class DerivedAccountsTests(unittest.TestCase):
    def test_volume_uses_prior_year_weights_and_is_scale_invariant(self):
        dates = [f'{y}-{m:02d}-01' for y in (2019, 2020, 2021) for m in (1, 4, 7, 10)]
        total = {d: 100 for d in dates}
        housing = {d: 20 for d in dates}
        real_total = {d: 220 if d.startswith('2021') else 200 for d in dates}
        real_housing = {d: 5 for d in dates}
        result = volumes([(total, real_total), (housing, real_housing)], [1, -1])
        self.assertEqual(result['2020-01-01'], 80)
        self.assertEqual(result['2021-01-01'], 90)
        self.assertEqual(result, volumes([(total, {d: x*4 for d,x in real_total.items()}),
                                          (housing, real_housing)], [1, -1]))

    def test_accounting_identities_use_common_dates(self):
        data = {'net': {'a': 1, 'b': 3}, 'other': {'a': 4}}
        self.assertEqual(calculate('NO_surplus', data), {'a': 5})
        data['adjustment'] = {'a': 1}
        self.assertEqual(calculate('NZ_rate', data), {'a': 20})

    def test_discovery_and_duplicate_guard(self):
        hit, = discover('derived_accounts', 'GB_demand')
        self.assertIn('Local estimate', hit['title'])
        with self.assertRaises(ValueError):
            clean([('2020-01-01', 1), ('2020-01-01', 2)])
