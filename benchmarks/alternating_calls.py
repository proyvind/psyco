"""Read a function count (1..3) per line and report CPU ns/call."""
import sys
import time


def add(a, b):
    return a + b


def sub(a, b):
    return a - b


def mul(a, b):
    return a * b


functions = (add, sub, mul)
if '--bind' in sys.argv:
    import psyco
    for fn in functions:
        psyco.bind(fn)

for line in sys.stdin:
    count = int(line)
    assert 1 <= count <= 3
    calls = functions[:count] * (120000 // count)
    expected = (40, 34, 111)[:count] * (120000 // count)
    assert tuple(fn(37, 3) for fn in calls) == expected
    start = time.process_time_ns()
    result = [fn(37, 3) for fn in calls]
    elapsed = time.process_time_ns() - start
    assert tuple(result) == expected
    print(elapsed / len(calls), flush=True)
