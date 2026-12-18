import unittest
from unittest.mock import patch, Mock
from src.connection import statistik_at, ine_pt
from src.connection.series import discover, download, get_metadata
from src.database import open_registry, register, refresh


class AustriaTests(unittest.TestCase):
    def test_series_selection_and_refresh(self):
        rows = [{'C-YEAR-0': '2023', 'C-AREA-0': 'AT', 'VALUE': '12,5'},
                {'C-YEAR-0': '2024', 'C-AREA-0': 'AT', 'VALUE': ':'},
                {'C-YEAR-0': '2023', 'C-AREA-0': 'X', 'VALUE': '42'}]
        with patch.object(statistik_at, 'get_data', return_value=rows), patch.object(statistik_at, 'get_metadata', return_value={'title': 'Example'}):
            hit = discover('statistik_at', 'OGD_TEST', members={'time_column': 'C-YEAR-0', 'value_column': 'VALUE', 'C-AREA-0': 'AT'})[0]
            data = download(**hit['parameters'])
            self.assertEqual(data['observations'], [{'date': '2023-01-01', 'value': 12.5}, {'date': '2024-01-01', 'value': None}])
            metadata = get_metadata(**hit['parameters'], downloaded=data)
            self.assertEqual(metadata['last_value'], 12.5)
            with open_registry(':memory:') as db:
                series_id = register(db, metadata)
                self.assertTrue(series_id.startswith('statistik_at:'))
                self.assertEqual(refresh(db, series_id)['last_value'], 12.5)
            with self.assertRaises(ValueError):
                discover('statistik_at', 'OGD_TEST', members={'time_column': 'C-YEAR-0', 'value_column': 'VALUE'})

    def test_mixed_annual_quarterly_provider_labels(self):
        rows = [{'C-TIME-0': 'year', 'F-VALUE': '6,2'},
                {'C-TIME-0': 'quarter', 'F-VALUE': '7,9'},
                {'C-TIME-0': 'quarter2', 'F-VALUE': '5,9'}]
        labels = [{'code': 'year', 'name': '2021'},
                  {'code': 'quarter', 'en_name': '1. quarter 2021'},
                  {'code': 'quarter2', 'en_name': '2. quarter 2021'}]
        with patch.object(statistik_at, 'get_data', return_value=rows), patch.object(statistik_at, 'get_metadata', return_value={}), patch.object(statistik_at, 'get_classification', return_value=labels):
            hit = discover('statistik_at', 'TEST', members={'time_column': 'C-TIME-0', 'value_column': 'F-VALUE', 'frequency': 'quarterly'})[0]
            self.assertEqual([x['value'] for x in download(**hit['parameters'])['observations']], [7.9, 5.9])
            with self.assertRaises(ValueError):
                discover('statistik_at', 'TEST', members={'time_column': 'C-TIME-0', 'value_column': 'F-VALUE'})
            self.assertNotEqual(statistik_at.identifier('TEST', 'C-TIME-0', 'F-VALUE', {}, 'annual'), statistik_at.identifier('TEST', 'C-TIME-0', 'F-VALUE', {}, 'quarterly'))

    def test_classification_and_duplicate_rejection(self):
        rows = [{'C-YEAR-0': 'A', 'VALUE': '2'}, {'C-YEAR-0': 'B', 'VALUE': '3'}]
        with patch.object(statistik_at, 'get_data', return_value=rows), patch.object(statistik_at, 'get_metadata', return_value={}), patch.object(statistik_at, 'get_classification', return_value=[{'code': 'A', 'name': '2023'}, {'code': 'B', 'name': '2023'}]):
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                statistik_at.selection('TEST', 'C-YEAR-0', 'VALUE', {})

    def test_english_ordinal_quarter_labels(self):
        rows = [{'C-TIME-0': f'Q{i}', 'F-VALUE': str(i)} for i in range(1, 5)]
        labels = [{'code': f'Q{i}', 'en_name': f'{ordinal} Quarter 1995'}
                  for i, ordinal in enumerate(('1st', '2nd', '3rd', '4th'), 1)]
        with patch.object(statistik_at, 'get_data', return_value=rows), patch.object(statistik_at, 'get_metadata', return_value={}), patch.object(statistik_at, 'get_classification', return_value=labels):
            hit = discover('statistik_at', 'TEST', members={'time_column': 'C-TIME-0', 'value_column': 'F-VALUE', 'frequency': 'quarterly'})[0]
            self.assertEqual([x['date'] for x in download(**hit['parameters'])['observations']],
                             ['1995-01-01', '1995-04-01', '1995-07-01', '1995-10-01'])


class PortugalTests(unittest.TestCase):
    meta = [{'Dimensoes': {'Descricao_Dim': [{'dim_num': '1'}, {'dim_num': '2'}, {'dim_num': '3'}]}}]
    data = [{'IndicadorDsg': 'Population', 'Dados': {'2023': [{'geocod': 'PT', 'dim_3': 'T', 'valor': '12'}], '2024': [{'geocod': 'PT', 'dim_3': 'T', 'valor': None}]}}]

    def test_series_roundtrip(self):
        with patch.object(ine_pt, 'get_metadata', return_value=self.meta), patch.object(ine_pt, 'get_data', return_value=self.data):
            hit = discover('ine_pt', '0012917', members={'geocod': 'PT', 'dim_3': 'T'})[0]
            data = download(**hit['parameters'])
            self.assertEqual(data['observations'][0], {'date': '2023-01-01', 'value': 12.0})
            metadata = get_metadata(**hit['parameters'], downloaded=data)
            self.assertEqual(metadata['last_value'], 12)
            with open_registry(':memory:') as db:
                series_id = register(db, metadata)
                self.assertTrue(series_id.startswith('ine_pt:'))
                self.assertEqual(refresh(db, series_id)['last_value'], 12)
            with self.assertRaises(ValueError): discover('ine_pt', '0012917', members={'geocod': 'PT'})

    def test_full_history_query(self):
        response = Mock()
        with patch.object(ine_pt.requests, 'get', return_value=response) as get:
            ine_pt.get_data('0012917', {'geocod': 'PT', 'dim_3': 'T'})
            self.assertEqual(get.call_args.kwargs['params'], {'op': 2, 'varcd': '0012917', 'lang': 'EN', 'Dim1': 'T', 'Dim2': 'PT', 'Dim3': 'T'})

    def test_periods_and_ambiguity(self):
        self.assertEqual(ine_pt._period('August 2026')[0], '2026-08-01')
        self.assertEqual(ine_pt._period('2nd Quarter 2026')[0], '2026-04-01')
        ambiguous = [{'Dados': {'2023': [{'geocod': 'PT', 'dim_3': 'T', 'valor': '1'}] * 2}}]
        with patch.object(ine_pt, 'get_metadata', return_value=self.meta), patch.object(ine_pt, 'get_data', return_value=ambiguous):
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                ine_pt.selection('0012917', {'geocod': 'PT', 'dim_3': 'T'})
