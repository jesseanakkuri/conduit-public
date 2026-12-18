import html
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.connection import stats_nz_headline as nz
from src.connection.series import download, get_metadata
from src.database import open_registry, register, refresh


class HeadlineTests(unittest.TestCase):
    def test_infoshare_cpi_checks_reference_and_component(self):
        body = ('Series_Reference,Period,Data_Value,Type,Group,Description\n'
                'CPIQ.SE9NS1130,2026.09,1348,Non-standard series,NA,All groups – goods component(1)\n'
                'CPIQ.SE9NS1140,2026.09,1397,Non-standard series,NA,All groups – services component(1)\n')
        response = SimpleNamespace(content=body.encode('cp1252'))
        with patch.object(nz, '_release_url', return_value='test'), patch.object(nz, '_get', return_value=response):
            data = download('stats_nz', headline_series='goods_cpi')
            self.assertEqual(data['observations'], [{'date': '2026-07-01', 'value': 1348.0}])
            response.content = body.replace('goods', 'services').encode()
            with self.assertRaisesRegex(ValueError, 'description changed'):
                download('stats_nz', headline_series='goods_cpi')

    def test_unemployment_and_registry_refresh(self):
        graph = 'Quarter,Mar-25,Jun-25\r\nMen,4,5\r\nTotal,4.5,4.6\r\n'
        obj = {'Title': 'Unemployment rate by sex, seasonally adjusted, March 2025–June 2025 quarters',
               'ClassName': 'SeriesGroup', 'Type': 'line', 'GraphCsvData': graph}
        page = html.escape(json.dumps(obj, separators=(',', ':')))
        with patch.object(nz, '_get', return_value=SimpleNamespace(text=page)):
            params = {'agency': 'stats_nz', 'headline_series': 'unemployment_rate'}
            metadata = get_metadata(**params)
            with open_registry(':memory:') as db:
                sid = register(db, metadata)
                record = refresh(db, sid)
                self.assertEqual(record['last_value'], 4.6)
                self.assertEqual(db.execute('select count(*) from observations').fetchone()[0], 2)

    def test_csv_selection_and_period(self):
        csv = ('Series_reference,Period,Data_value,UNITS,Group,Series_title_1\n'
               'CPIQ.SE9A,2026.06,NA,Index,CPI All Groups for New Zealand,All groups\n'
               'CPIQ.SE9A,2026.09,1368,Index,CPI All Groups for New Zealand,All groups\n')
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.encode())):
            result = download('stats_nz', headline_series='cpi')
            self.assertEqual(result['observations'], [{'date': '2026-04-01', 'value': None}, {'date': '2026-07-01', 'value': 1368.0}])
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.replace('All groups', 'Other').encode())):
            with self.assertRaises(ValueError):
                download('stats_nz', headline_series='cpi')

    def test_latest_release_selection(self):
        page = ('{"Name":"gross-domestic-product-june-2025-quarter.csv","DocumentLink":"/old.csv"}'
                '{"Name":"gross-domestic-product-march-2026-quarter.csv","DocumentLink":"/new.csv"}')
        with patch.object(nz, '_get', return_value=SimpleNamespace(text=page)):
            self.assertEqual(nz._release_url(nz.HEADLINES['gdp']), 'https://www.stats.govt.nz/new.csv')

    def test_expenditure_component_checks_sector_and_scale(self):
        csv = ('Series_reference,Period,Data_value,UNITS,MAGNITUDE,Group,Series_title_1,Series_title_2,Series_title_3\n'
               'SNEQ.SG02RSC30P30C,2026.06,456,Dollars,6,"Series, GDP(E), Chain volume, SA, Institutional sector, FCE",Final Consumption Expenditure,General Government,\n')
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.encode())):
            data = download('stats_nz', headline_series='government_consumption_real')
            self.assertEqual(data['observations'], [{'date': '2026-04-01', 'value': 456.0}])
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.replace('General Government', 'Households').encode())):
            with self.assertRaisesRegex(ValueError, 'description changed'):
                download('stats_nz', headline_series='government_consumption_real')

    def test_gdp_deflator_accepts_index_scale(self):
        csv = ('Series_reference,Period,Data_value,UNITS,MAGNITUDE,Group,Series_title_1,Series_title_2,Series_title_3\n'
               'SNEQ.SG08NSC00B15,2026.06,130,Index,0,"Series, Implicit price deflator, Seasonally adjusted, Total",Gross Domestic Product - expenditure measure,,\n')
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.encode())):
            data = download('stats_nz', headline_series='gdp_deflator')
            self.assertEqual(data['observations'], [{'date': '2026-04-01', 'value': 130.0}])

    def test_income_compensation_checks_series_description(self):
        csv = ('Series_reference,Period,Data_value,UNITS,MAGNITUDE,Group,Series_title_1,Series_title_2,Series_title_3\n'
               'SNEQ.SG03SD01R000S900,2026.06,49752,Dollars,6,"GDP(I), current prices",Seasonally Adjusted,Compensation of employees receivable,Total\n')
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.encode())):
            data = download('stats_nz', headline_series='compensation_nominal')
            self.assertEqual(data['observations'], [{'date': '2026-04-01', 'value': 49752.0}])

    def test_experimental_sector_checks_household_and_unit(self):
        csv = ('Series_reference,period,value,Status,Units,Magnitude,seasonality,SNA_Account,Transaction,Transaction_Label,Sector,Sector_name\n'
               'SNEQ.SG04SB06G000S500,2026.06,69269,Experimental,Dollars,6,S,Income and Outlay,B06G,Gross disposable income,5,Households\n')
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.encode())):
            self.assertEqual(download('stats_nz', headline_series='household_disposable_income')['observations'][0]['value'], 69269.0)
        with patch.object(nz, '_release_url', return_value='https://www.stats.govt.nz/test.csv'), patch.object(nz, '_get', return_value=SimpleNamespace(content=csv.replace('Households', 'Corporations').encode())):
            with self.assertRaisesRegex(ValueError, 'description changed'):
                download('stats_nz', headline_series='household_disposable_income')


if __name__ == '__main__': unittest.main()
