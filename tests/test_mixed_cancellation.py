"""Check intermediate rounding, result type, zero sign and exception class."""
import itertools
import operator
import struct
import unittest

import psyco


def add_scale(x, y, z):
    return (x + y) * z


def scale_add(x, y, z):
    return x * y + z


def add_divide(x, y, z):
    return (x + y) / z


def outcome(fn, args):
    try:
        value = fn(*args)
    except ArithmeticError as exc:
        return type(exc)
    return type(value), struct.pack(">d", value) if type(value) is float else value


class MixedCancellation(unittest.TestCase):
    def test_intermediate_rounding(self):
        p = 2**53
        values = (0, -0.0, 1, -1.0, p+1, -p-1, float(p), -float(p),
                  -(2**63), 2**63-1, 2**1024, 5e-324, 1e308)
        cases = (
            (add_scale, lambda a,b,c: operator.mul(operator.add(a,b), c)),
            (scale_add, lambda a,b,c: operator.add(operator.mul(a,b), c)),
            (add_divide, lambda a,b,c: operator.truediv(operator.add(a,b), c)),
        )
        for fn, reference in cases:
            proxy = psyco.proxy(fn)
            self.check_calls(proxy, reference, values)
            psyco.bind(fn)
            try:
                self.check_calls(fn, reference, values)
            finally:
                psyco.unbind(fn)

    def check_calls(self, fn, reference, values):
        for _ in range(256):
            fn(1, 2, 3)
        for args in itertools.product(values, repeat=3):
            self.assertEqual(outcome(fn, args), outcome(reference, args),
                             (fn, args))


if __name__ == "__main__":
    unittest.main()
