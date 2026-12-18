import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.connection import ssb_release
from src.connection.series import download


class SsbReleaseTests(unittest.TestCase):
    def test_quarters_only_and_series_identity(self):
        table = {'caption': {'content': 'Production and income for Norway. Main aggregates. NOK million'},
                 'thead': [{'tr': [{'th': ['2025', '1st quarter 2026', '2nd quarter 2026']}]}],
                 'tbody': [{'tr': [{'th': ['= GROSS NATIONAL INCOME'], 'td': ['500', '120', '130']}]}]}
        payload = {'props': {'accordions': [{'props': {'table': table}}]}}
        page = '<script data-react4xp-ref="figures" type="application/json">' + json.dumps(payload) + '</script>'
        with patch.object(ssb_release, '_get', return_value=SimpleNamespace(text=page)):
            result = download('ssb', release_series='gross_national_income')
        self.assertEqual(result['observations'], [{'date': '2026-01-01', 'value': 120.0},
                                                   {'date': '2026-04-01', 'value': 130.0}])

    def test_missing_table_fails_closed(self):
        with patch.object(ssb_release, '_get', return_value=SimpleNamespace(text='<html></html>')):
            with self.assertRaisesRegex(ValueError, 'not uniquely identified'):
                ssb_release.get_series('gross_national_income')


if __name__ == '__main__': unittest.main()
