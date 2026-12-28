import operator
import unittest

import psyco


class ReplayTest(unittest.TestCase):
    def test_word_boundaries(self):
        for fn, reference in ((lambda x, y: x + y, operator.add),
                              (lambda x, y: x - y, operator.sub),
                              (lambda x, y: x * y, operator.mul),
                              (lambda x, y: x / y, operator.truediv)):
            psyco.bind(fn)
            try:
                for i in range(128):
                    self.assertEqual(fn(i, 3), reference(i, 3))
                for shift in (30, 60, 63, 64, 89, 90, 91, 255, 1023):
                    for sign in (-1, 1):
                        for delta in (-1, 0, 1):
                            n = sign * (1 << shift) + delta
                            for pair in ((n, 3), (3, n), (n, 0), (n, 0.5)):
                                try:
                                    expected = reference(*pair)
                                except ArithmeticError as exc:
                                    self.assertRaises(type(exc), fn, *pair)
                                else:
                                    result = fn(*pair)
                                    self.assertIs(type(result), type(expected))
                                    self.assertEqual(result, expected)
            finally:
                psyco.unbind(fn)


if __name__ == '__main__':
    unittest.main()
