"""Measure one- and two-field predicates on a controlled receiver."""
import json
import sys
from time import perf_counter

class Box:
    def __init__(self, ready, waiting):
        self.ready = ready
        self.waiting = waiting

def ready(box):
    return box.ready

def runnable(box):
    return box.ready and not box.waiting

def count(predicate, inputs):
    return sum(1 for _ in range(180) for item in inputs if predicate(item))

boxes = tuple(Box(bool(i & 1), bool(i & 2)) for i in range(96))
mode = sys.argv[1]
if mode not in ("plain", "psyco"):
    raise ValueError("expected plain or psyco mode")
if mode == "psyco":
    import psyco
    adapt = psyco.proxy
else:
    adapt = lambda f: f
cases = {}
for predicate, expected in ((ready, 8640), (runnable, 4320)):
    start = perf_counter()
    fast = adapt(predicate)
    assert fast(boxes[0]) is False
    first = perf_counter() - start
    for _ in range(8):
        assert count(fast, boxes) == expected
    values = []
    for _ in range(7):
        start = perf_counter()
        result = count(fast, boxes)
        duration = perf_counter() - start
        assert result == expected
        values.append(duration/(180*len(boxes)))
    cases[predicate.__name__] = {"result": expected, "first_seconds": first, "samples_seconds": values}
print(json.dumps(cases))
