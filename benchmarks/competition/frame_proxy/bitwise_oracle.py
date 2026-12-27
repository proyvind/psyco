"""Compare a warmed bitwise proxy with the corresponding Python operator."""
import operator
import random
import sys

import psyco


def outcome(op, x, y):
    try:
        result = op(x, y)
    except (TypeError, ValueError, OverflowError) as exc:
        return type(exc), exc.args
    return type(result), result


def main():
    rng = random.Random(20261227)
    values = [True, False, 0, 0.5, -1.0, None]
    for bits in (1, 15, 30, 31, 32, 53, 62, 63, 64, 65, 127, 255):
        values.extend(sign * (1 << bits) + d for sign in (-1, 1) for d in (-1, 0, 1))
    shifts = [-128, -64, -1, 0, 1, 2, 30, 31, 32, 62, 63, 64, 65, 127, 2048,
              True, False, None, 0.25]
    for symbol, reference in (('&', operator.and_), ('|', operator.or_),
                              ('^', operator.xor), ('<<', operator.lshift),
                              ('>>', operator.rshift)):
        fn = eval("lambda x, y: x " + symbol + " y")
        proxy = psyco.proxy(fn)
        for _ in range(64):
            assert proxy(9, 2) == reference(9, 2)
        right = shifts if symbol in ('<<', '>>') else values
        for i in range(16384):
            x = rng.choice(values) if i % 2 else rng.randint(-(1 << 63), (1 << 63) - 1)
            y = rng.choice(right)
            assert outcome(proxy, x, y) == outcome(reference, x, y), (symbol, x, y)
        if hasattr(psyco._psyco, '_set_compiler'):
            events = []

            def trace(frame, event, arg):
                if frame.f_code is proxy.__code__:
                    events.append(event)
                return trace

            old = sys.gettrace()
            try:
                sys.settrace(trace)
                assert proxy(9, 2) == reference(9, 2)
                assert outcome(proxy, 1.5, 1)[0] is TypeError
            finally:
                sys.settrace(old)
            assert events.count('call') == 2 and events.count('exception') == 1, events
        print(symbol, '16384 outcomes matched')


if __name__ == '__main__':
    main()
