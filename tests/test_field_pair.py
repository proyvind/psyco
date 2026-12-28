"""Differential checks for short-circuit field reads."""
import unittest

import psyco


class FieldPairTest(unittest.TestCase):
    def test_pair(self):
        class Row:
            pass

        class Guard:
            def __bool__(self):
                calls.append(self)
                return True

        calls = []
        row = Row()
        for expression in ('x.a and x.b', 'x.a or x.b', 'not x.a and x.b',
                           'x.a or not x.b', 'not x.a or not x.b'):
            fn = eval('lambda x: ' + expression)
            reference = eval('lambda x: ' + expression)
            psyco.bind(fn)
            try:
                for i in range(100):
                    row.a, row.b = bool(i & 1), bool(i & 2)
                    self.assertIs(fn(row), reference(row))
                for a in (False, True, None, 0, 1, [], Guard()):
                    for b in (None, False, True, [], object(), Guard()):
                        row.a, row.b = a, b
                        calls.clear()
                        expected = reference(row)
                        events = calls.copy()
                        calls.clear()
                        self.assertIs(fn(row), expected)
                        self.assertEqual(calls, events)
                del row.b
                for row.a in (False, True):
                    try:
                        expected = reference(row)
                    except AttributeError:
                        self.assertRaises(AttributeError, fn, row)
                    else:
                        self.assertIs(fn(row), expected)
                Row.b = property(lambda self: self)
                for row.a in (False, True):
                    self.assertIs(fn(row), reference(row))
                del Row.b
            finally:
                psyco.unbind(fn)


if __name__ == '__main__':
    unittest.main()
