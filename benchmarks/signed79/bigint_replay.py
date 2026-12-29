"""Read case numbers 1..3 from stdin and emit CPU ns per call."""
import operator
import sys
import time


def add(x, y):
    return x + y


if '--bind' in sys.argv:
    import psyco
    psyco.bind(add)

for i in range(256):
    assert add(i, 3) == i + 3
for line in sys.stdin:
    shift = (8, 62, 90)[int(line) - 1]
    left = [(-1 if i & 1 else 1) * ((1 << shift) + i) for i in range(1024)]
    right = [i % 71 - 35 for i in range(1024)]
    expected = list(map(operator.add, left, right))
    assert list(map(add, left, right)) == expected
    start = time.process_time_ns()
    for _ in range(64):
        result = list(map(add, left, right))
    elapsed = time.process_time_ns() - start
    assert result == expected
    print(elapsed / 65536, flush=True)
