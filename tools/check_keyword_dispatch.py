"""Generate signature cases and compare the proxy with a plain CPython copy."""
import json
import random
import sys

import psyco


def fn(a, b, /, c, d=4, e=5, *, k, l=7, m=11):
    return a + b * 2 + c * 3 + d * 5 + e * 7 + k + l + m


def outcome(f, args, kwargs):
    try:
        value = f(*args, **kwargs)
        return type(value), value
    except TypeError as exc:
        return type(exc), exc.args


fast = psyco.proxy(fn)
rng = random.Random(17851)
names = ('a', 'b', 'c', 'd', 'e', 'k', 'l', 'm', 'extra')
for i in range(1800):
    if i % 37 == 0:
        fn.__defaults__ = fast.__defaults__ = (rng.randrange(20), rng.randrange(20))
        fn.__kwdefaults__ = fast.__kwdefaults__ = {'l': rng.randrange(20), 'm': rng.randrange(20)}
    nargs = rng.randrange(7)
    args = tuple(rng.randrange(-20, 20) for _ in range(nargs))
    keys = rng.sample(names, rng.randrange(len(names)+1))
    kwargs = {k:rng.randrange(-20,20) for k in keys}
    want = outcome(fn, args, kwargs)
    got = outcome(fast, args, kwargs)
    assert got == want, (i,args,kwargs,want,got)
print(json.dumps({"runtime":sys.version.split()[0],"comparisons":1800,"matches":1800,
                  "gil":getattr(sys,"_is_gil_enabled",lambda:True)()}))
