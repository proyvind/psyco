"""Compare operation order, bit patterns, results and exceptions with CPython."""
from itertools import product
import math
import struct
import psyco
from psyco.fields import lower_frame
from psyco.compiler import lower

def outcome(fn, args):
    try:
        value = fn(*args)
    except Exception as exc:
        return type(exc), str(exc)
    if type(value) is float:
        return float, 'nan' if math.isnan(value) else struct.pack('>d', value)
    return type(value), value

values = (False, True, 0, 1, -3, 2**53+1, -(2**53), 2**63-1, -(2**63), 2**1050,
          0.0, -0.0, 1.25, -3.75, 5e-324, 1e308, math.inf, -math.inf, math.nan, None)
count = 0
for fn in (lambda a,b,c: a*b+c, lambda a,b,c: a*b-c, lambda a,b,c: (a+b)/c,
           lambda a,b,c: (a-b)/c, lambda a,b,c: a*b/c):
    assert lower_frame(fn.__code__) == lower(fn.__code__)
    proxy = psyco.proxy(fn)
    for args in product(values, repeat=3):
        actual = outcome(proxy, args)
        expected = outcome(fn, args)
        assert actual == expected, (fn, args, actual, expected)
        count += 1
print(count, 'compound comparisons')
