import unittest
from types import SimpleNamespace

from src.connection.destatis_sector import parse


class DestatisSectorTests(unittest.TestCase):
    def test_inventory_excludes_valuables_and_checks_sector(self):
        rows = [(), (1991,), ('EUR bn',), (), (None, None, None, 'Total economy'),
                (), (), (None, None, None, 'S.1'), ('P.53', None, 'Valuables', 4),
                ('P.52', None, 'Changes in inventories', -1.2)]
        class Book(dict):
            sheetnames = ['1991']
        book = Book({'1991': SimpleNamespace(values=rows)})
        self.assertEqual(parse(book), [('1991', -1.2)])
        rows[7] = (None, None, None, 'S.11')
        with self.assertRaises(ValueError):
            parse(book)
