"""Compare portable dispatchers sharing the installed native extension.

Run with baseline installed and pass the candidate site-packages directory.
Results are CPU nanoseconds per call after two warmup rounds.
"""
import importlib.util
import json
import sys
import time
from pathlib import Path

import psyco


def add(a=19, b=23):
    return a + b


def measure(fn, omitted, keyword):
    start = time.process_time_ns()
    if keyword:
        total = sum(fn(19, b=23) for _ in range(40000))
    elif omitted == 2:
        total = sum(fn() for _ in range(40000))
    elif omitted == 1:
        total = sum(fn(19) for _ in range(40000))
    else:
        total = sum(fn(19, 23) for _ in range(40000))
    elapsed = time.process_time_ns() - start
    if total != 1680000:
        raise ValueError(total)
    return elapsed / 40000


def main():
    if psyco.proxy.__module__ != "psyco.portable_api":
        raise RuntimeError("requires portable backend")
    path = Path(sys.argv[1]) / "psyco" / "portable_api.py"
    spec = importlib.util.spec_from_file_location("psyco.candidate", path)
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    funcs = dict(base=psyco.proxy(add), candidate=candidate.proxy(add), plain=add)
    for omitted, keyword in ((0, False), (1, False), (2, False), (0, True)):
        samples = {key: [] for key in funcs}
        for i in range(32):
            for key in (funcs if i % 2 else reversed(funcs)):
                value = measure(funcs[key], omitted, keyword)
                if i >= 2:
                    samples[key].append(value)
        print(json.dumps(dict(omitted=omitted, keyword=keyword, samples=samples)))


if __name__ == "__main__":
    main()
