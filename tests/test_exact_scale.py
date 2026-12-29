import sys
import unittest

import psyco


def scale(a, b, c):
    return (a + b) * c


class ExactScale(unittest.TestCase):
    def test_integer_product(self):
        fn = psyco.proxy(scale)
        high = 2**63
        for a, b in [(high-1, 0), (-high, 0), (high-1, 1), (-high, -1),
                     (2**53+1, -2**53), (high, -high), (True, False)]:
            for c in (-high, -2, -1, 0, 1, 2, high-1, high, True):
                actual = fn(a, b, c)
                self.assertIs(type(actual), int)
                self.assertEqual(actual, (a + b) * c)

        class Factor(int):
            def __rmul__(self, other):
                return ("custom", other)

        self.assertEqual(fn(1, 2, Factor(4)), ("custom", 3))

    def test_rounding_and_guards(self):
        fn = psyco.proxy(scale)
        for i in range(256):
            fn(1, 2, 3)
        p = 2**53
        for a, b in [(p+1, -p), (p, 1), (p, 3), (-p, -3),
                     (2**63-1, 1), (-2**63, -1), (1, -1)]:
            for c in (-0.0, 0.5, -5e-324, 1e308):
                self.assertEqual(fn(a, b, c).hex(), ((a+b)*c).hex())
        with self.assertRaises(OverflowError):
            fn(2**1024, 0, 0.0)

        class Offset(int):
            def __add__(self, other):
                return 17

        self.assertEqual(fn(Offset(1), 2, 0.5), 8.5)
        events = []
        old = sys.gettrace()
        try:
            sys.settrace(lambda f, e, v: events.append(f.f_code))
            self.assertEqual(fn(p+1, -p, 0.5), 0.5)
        finally:
            sys.settrace(old)
        self.assertIn(scale.__code__, events)


if __name__ == '__main__':
    unittest.main()
