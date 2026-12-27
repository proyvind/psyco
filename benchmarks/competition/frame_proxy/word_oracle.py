"""Check both argument positions, exceptional replay, and trace transparency."""
import operator
import struct
import sys
from itertools import product
import psyco

def outcome(f, x, y):
    try:
        r = f(x, y)
    except Exception as e:
        return type(e), str(e)
    return type(r), struct.pack('>d', r) if type(r) is float else r

def verify():
    values = [False, True, -1, 0, 1, -0.0, 1.25, None]
    for bits in (15, 30, 31, 53, 60, 62, 63, 64, 65, 128, 1024, 2048):
        for sign in (-1, 1):
            values.extend([sign * (1 << bits) + d for d in (-1, 0, 1)])
    total = 0
    for symbol, expected in [('+', operator.add), ('-', operator.sub), ('*', operator.mul),
                             ('/', operator.truediv), ('//', operator.floordiv),
                             ('%', operator.mod), ('&', operator.and_), ('^', operator.xor)]:
        fn = eval('lambda x, y: x ' + symbol + ' y')
        fast = psyco.proxy(fn)
        fast(2, 3)
        for x, y in product(values, repeat=2):
            assert outcome(fast, x, y) == outcome(expected, x, y), (symbol, x, y)
            total += 1
    def subtract(x, y):
        return x - y
    p = psyco.proxy(subtract)
    p(1, 2)
    if hasattr(psyco._psyco, '_set_compiler'):
        events = []
        def trace(frame, event, arg):
            if frame.f_code is p.__code__:
                events.append(event)
            return trace
        before = sys.gettrace()
        try:
            sys.settrace(trace)
            assert p(2**1024, 1) == 2**1024 - 1
            assert outcome(p, 2**2048, 0.5)[0] is OverflowError
        finally:
            sys.settrace(before)
        assert events.count('call') == 2 and events.count('exception') == 1, events
        print(events)
    print(total, 'matched outcomes')

if __name__ == '__main__':
    verify()
