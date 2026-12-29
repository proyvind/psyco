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


    def test_top_digit_and_carry(self):
        def increment(x):
            return x + 1

        psyco.bind(increment)
        self.addCleanup(psyco.unbind, increment)
        for i in range(128):
            self.assertEqual(increment(i), i + 1)
        mask = (1 << 30) - 1
        values = [sign * ((high << 60) | (middle << 30) | low)
                  for high in (1, 2, 3, 4, 5, 6, 7, 8, 9, mask)
                  for middle in (0, 1, mask)
                  for low in (0, 1, mask)
                  for sign in (-1, 1)]
        self.assertEqual(list(map(increment, values)), [x + 1 for x in values])


if __name__ == '__main__':
    unittest.main()
