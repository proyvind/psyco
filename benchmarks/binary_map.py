"""Measure positional binary calls. Pass --bind for Psyco, otherwise plain Python."""
import json
import operator
import sys
import time

ops = [(lambda x, y: x + y, operator.add),
       (lambda x, y: x - y, operator.sub),
       (lambda x, y: x * y, operator.mul),
       (lambda x, y: x & y, operator.and_),
       (lambda x, y: x | y, operator.or_),
       (lambda x, y: x ^ y, operator.xor)]
if '--bind' in sys.argv:
    import psyco
    for fn, _ in ops:
        psyco.bind(fn)

for line in sys.stdin:
    fn, op = ops[int(line)]
    left = list(range(-1024, 1024))
    right = list(range(2048))
    expected = list(map(op, left, right))
    assert list(map(fn, left, right)) == expected
    start = time.process_time_ns()
    for _ in range(80):
        result = list(map(fn, left, right))
    elapsed = time.process_time_ns() - start
    assert result == expected
    print(elapsed / (80 * len(left)), flush=True)
