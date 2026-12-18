import unittest
from unittest.mock import patch

from src.connection import ine_es


class IneOperationTests(unittest.TestCase):
    def test_resolves_catalogue_operation_code_before_series_search(self):
        with patch.object(ine_es, 'search_operations', return_value=[{'Codigo': 'CTNFSI', 'Id': 246}]), \
             patch.object(ine_es, '_pages', return_value=iter([{'COD': 'CTNFSI11270'}])) as pages:
            self.assertEqual(list(ine_es.list_timeseries('CTNFSI')), [{'COD': 'CTNFSI11270'}])
            pages.assert_called_once_with('SERIES_OPERACION', 246)

    def test_unknown_operation_is_not_silently_treated_as_empty(self):
        with patch.object(ine_es, 'search_operations', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'not found or ambiguous'):
                list(ine_es.list_timeseries('UNKNOWN'))

    def test_selects_current_operation_over_archived_base(self):
        entries = [{'Codigo': 'CTNFSI', 'Id': 86, 'Nombre': 'Quarterly accounts. Base 2008'},
                   {'Codigo': 'CTNFSI', 'Id': 246, 'Nombre': 'Quarterly accounts'}]
        with patch.object(ine_es, 'search_operations', return_value=entries), \
             patch.object(ine_es, '_pages', return_value=iter([])) as pages:
            list(ine_es.list_timeseries('CTNFSI'))
            pages.assert_called_once_with('SERIES_OPERACION', 246)


if __name__ == '__main__': unittest.main()
