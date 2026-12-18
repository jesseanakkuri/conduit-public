import unittest
from unittest.mock import patch

from src.connection import statbel_be
from src.connection.series import discover, download, get_metadata

VIEW = 'c42c9c16-9330-437b-9608-13781b795ec1'


class StatbelTests(unittest.TestCase):
    def test_discover_download_metadata(self):
        facts = [{'Productgroep': 'Benzines', 'Product': 'E5', 'Dag': '14dec26', 'Prijs': 1.8},
                 {'Productgroep': 'Benzines', 'Product': 'E5', 'Dag': '15dec26', 'Prijs': None},
                 {'Productgroep': 'Benzines', 'Product': 'E10', 'Dag': '14dec26', 'Prijs': 2}]
        with patch.object(statbel_be, 'get_facts', return_value=facts), patch.object(statbel_be, 'get_view', return_value={'id': VIEW}):
            hit = discover('statbel_be', VIEW, members={'time_column': 'Dag', 'value_column': 'Prijs', 'Product': 'E5'})[0]
            result = download(**hit['parameters'])
            meta = get_metadata(**hit['parameters'], downloaded=result)
        self.assertEqual(result['observations'], [{'date': '2026-12-14', 'value': 1.8}, {'date': '2026-12-15', 'value': None}])
        self.assertEqual(meta['last_value'], 1.8)
        self.assertEqual(meta['frequency'], 'daily')
        self.assertEqual(meta['provider'], 'Statbel')

    def test_ambiguous_duplicate_and_invalid_period(self):
        facts = [{'time': '2024', 'value': 1, 'region': 'A'}, {'time': '2025', 'value': 2, 'region': 'B'}]
        with patch.object(statbel_be, 'get_facts', return_value=facts):
            with self.assertRaisesRegex(ValueError, 'region'):
                statbel_be.selection(VIEW, 'time', 'value', {})
        facts[1]['time'] = '2024'
        facts[1]['region'] = 'A'
        with patch.object(statbel_be, 'get_facts', return_value=facts):
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                statbel_be.selection(VIEW, 'time', 'value', {})
        with self.assertRaises(ValueError): statbel_be.period_date('2024-W01')
        with self.assertRaises(ValueError): statbel_be.get_facts('../bad')

    def test_null_dimension_selects_total_rows(self):
        facts = [{'Year': '2024', 'Region': None, 'Rate': 0.058},
                 {'Year': '2024', 'Region': 'Flanders', 'Rate': 0.03},
                 {'Year': '2025', 'Region': None, 'Rate': 0.062}]
        with patch.object(statbel_be, 'get_facts', return_value=facts), \
             patch.object(statbel_be, 'get_view', return_value={'id': VIEW}):
            result = statbel_be.get_timeseries(view_id=VIEW, time_column='Year', value_column='Rate', dimensions={'Region': None})
        self.assertEqual(result, [('2024-01-01', 0.058), ('2025-01-01', 0.062)])

    def test_periods(self):
        self.assertEqual(statbel_be.period_date('2025Q2'), ('2025-04-01', 'quarterly'))
        self.assertEqual(statbel_be.period_date('2025-03'), ('2025-03-01', 'monthly'))


if __name__ == '__main__': unittest.main()
