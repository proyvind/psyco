"""Compare the cold frame shortcuts with the general compiler and Python."""
import sys, math, struct, psyco
from psyco.fields import lower_frame
from psyco.compiler import lower

def result(fn, x, y):
    try:
        z = fn(x, y)
    except Exception as e:
        return type(e), str(e)
    kind = type(z)
    if kind is float:
        z = 'nan' if math.isnan(z) else struct.pack('>d', z)
    return kind, z

values = [0, 1, -1, 2**53 + 1, -(2**63), 2**64, 2**1100, 0.0, -0.0,
          0.1, 1.25, -2.5, -1e308, 5e-324, float('inf'), float('-inf'),
          float('nan'), False, True, 1+2j, None]
count = 0
for fn in (lambda x,y:x+y, lambda x,y:x-y, lambda x,y:x*y, lambda x,y:x/y):
    assert lower_frame(fn.__code__) == lower(fn.__code__)
    p = psyco.proxy(fn)
    for x in values:
        for y in values:
            a = result(fn, x, y)
            b = result(p, x, y)
            assert a == b or (isinstance(a[1], complex) and isinstance(b[1], complex)
                and all(u == v or (math.isnan(u) and math.isnan(v)) for u, v in
                        ((a[1].real,b[1].real),(a[1].imag,b[1].imag)))), (fn, x, y, a, b)
            count += 1
print(count, 'binary comparisons')
