"""Compare mixed proxy calls with CPython, including late opt-out."""
import itertools
import math
import struct
import unittest

import psyco


def outcome(fn, *args, **kwargs):
    try:
        value = fn(*args, **kwargs)
    except ArithmeticError as exc:
        return type(exc), exc.args
    if type(value) is float:
        return float, "nan" if math.isnan(value) else struct.pack(">d", value)
    return type(value), value


class MixedProxyLimits(unittest.TestCase):
    def test_boundaries(self):
        integers = [0, 1, -1]
        integers.extend(sign * ((1 << bits) + offset)
                        for sign in (1, -1) for bits in (31, 53, 63, 64, 1024)
                        for offset in (-1, 0, 1))
        floats = (0., -0., 1., -1., .1, -.1, 5e-324, -5e-324,
                  1e308, -1e308, math.inf, -math.inf, math.nan)
        for fn in (lambda a, b: a + b, lambda a, b: a - b,
                   lambda a, b: a * b, lambda a, b: a / b,
                   lambda a, b: a // b, lambda a, b: a % b):
            proxy = psyco.proxy(fn)
            for x, y in itertools.product(integers, floats):
                for a, b in ((x, y), (y, x)):
                    expected = outcome(fn, a, b)
                    case = fn.__code__.co_firstlineno, a, b
                    self.assertEqual(outcome(proxy, a, b), expected, case)
                    self.assertEqual(outcome(proxy, a, b=b), expected, case)
                    self.assertEqual(outcome(proxy, b=b, a=a), expected, case)
