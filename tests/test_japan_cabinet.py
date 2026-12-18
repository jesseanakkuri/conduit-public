import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.connection import japan_cabinet as cabinet
from src.connection.series import get_metadata
from src.database import open_registry, register, refresh


class CabinetQuarterlyTests(unittest.TestCase):
    def test_private_deflator_is_an_index(self):
        page = ''.join(f'<a href="/{file}.csv">{label} (csv:21KB)</a>' for file, label in [
            ('a', 'Real, Seasonally Adjusted Series'), ('b', 'Real, Seasonally Adjusted Series'),
            ('c', 'Level and Percent Change'), ('def-qk2632', 'Seasonally Adjusted Series')])
        csv = ('title\n"Deflators, Seasonally Adjusted Series",,(Calendar Year of 2020 = 100)\n'
               'a\nb\nc\n,GDP,PrivateConsumption\n,,\n2026/ 1- 3.,100,116.2\n')
        def get(url):
            return SimpleNamespace(content=(csv if url.endswith('def-qk2632.csv') else page).encode())
        with patch.object(cabinet, '_latest_release', return_value=('archive', 'https://www.esri.cao.go.jp/release')), \
             patch.object(cabinet, '_get', side_effect=get):
            meta = get_metadata('japan_cabinet', headline_series='private_consumption_deflator')
            self.assertEqual((meta['unit'], meta['scalar_unit'], meta['reference_period']), ('index', 1, '2020'))
            self.assertEqual(meta['annualization'], 'not_applicable')
            csv = csv.replace('2020', '2025')
            with self.assertRaisesRegex(ValueError, 'reference year changed'):
                cabinet.get_series('private_consumption_deflator')

    def test_latest_release_and_registry_refresh(self):
        archive = 'https://www.esri.cao.go.jp/en/sna/data/sokuhou/files/2026/toukei_2026.html'
        release = 'https://www.esri.cao.go.jp/en/sna/data/sokuhou/files/2026/qe263_2/gdemenuea.html'
        page = ('<a href="/test1.csv">Real, Seasonally Adjusted Series (csv:42KB)</a>'
                '<a href="/test2.csv">Real, Seasonally Adjusted Series (csv:36KB)</a>'
                '<a href="/pay.csv">Level and Percent Change (csv:16KB)</a>')
        data = ('title,,\n"Real, Seasonally Adjusted Series",,"(Billions of Chained (2020) Yen)"\n'
                ',,\n,,\n,,\n,GDP,PrivateConsumption\n,,\n'
                '2025/ 1- 3.,1,"2,500.0"\n4- 6.,1,2600.0\n')
        def get(url):
            if url == archive:
                body = f'<a href="{release}">Quarterly Estimates of GDP (Second preliminary)</a>'
            elif url == release: body = page
            else: body = data
            return SimpleNamespace(content=body.encode('cp932'))
        with patch.object(cabinet, '_get', side_effect=get), patch.object(cabinet, 'date') as today:
            from datetime import date
            today.today.return_value = date(2026, 12, 11)
            today.side_effect = date
            metadata = get_metadata('japan_cabinet', headline_series='private_consumption_real')
            with open_registry(':memory:') as db:
                sid = register(db, metadata)
                result = refresh(db, sid)
                self.assertEqual(result['last_value'], 2600.0)
                self.assertEqual(metadata['annualization'], 'annual_rate')
                self.assertEqual(metadata['reference_period'], '2020')
                self.assertEqual(db.execute('select count(*) from observations').fetchone()[0], 2)

    def test_changed_heading_fails_closed(self):
        page = ('<a href="/a.csv">Real, Seasonally Adjusted Series (csv:1KB)</a>'
                '<a href="/b.csv">Real, Seasonally Adjusted Series (csv:1KB)</a>'
                '<a href="/c.csv">Level and Percent Change (csv:1KB)</a>')
        data = 'a\n"Real, Seasonally Adjusted Series",,"(Billions of Chained (2020) Yen)"\na\na\na\n,GDP,Other\n'
        with patch.object(cabinet, '_latest_release', return_value=('archive', 'https://www.esri.cao.go.jp/release')), \
             patch.object(cabinet, '_get', side_effect=[SimpleNamespace(content=page.encode()), SimpleNamespace(content=data.encode())]):
            with self.assertRaisesRegex(ValueError, 'heading changed'):
                cabinet.get_series('private_consumption_real')


if __name__ == '__main__': unittest.main()
