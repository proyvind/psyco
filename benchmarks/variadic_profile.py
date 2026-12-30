"""Run with previous installation on PYTHONPATH and candidate site dir as argv[1]."""
import importlib.util
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

from psyco import portable_api


def positional(x, *args):
    return x + args[0]


def named(x, **kwargs):
    return x + kwargs["delta"]


def measure(api, keyword):
    if api:
        api.full(module=globals())
    try:
        start = time.process_time_ns()
        if keyword:
            total = sum(named(3, delta=0.5) for _ in range(12000))
        else:
            total = sum(positional(3, 0.5) for _ in range(12000))
        elapsed = time.process_time_ns() - start
        if total != 42000:
            raise ValueError(total)
        return elapsed
    finally:
        if api:
            api.stop()


def main():
    path = Path(sys.argv[1]) / "psyco" / "portable_api.py"
    spec = importlib.util.spec_from_file_location("psyco.alternate", path)
    alternate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(alternate)
    modes = [None, portable_api, alternate]
    for keyword in (False, True):
        rows = []
        for i in range(34):
            row = [0] * 3
            for j in (i % 3, (i + 1) % 3, (i + 2) % 3):
                row[j] = measure(modes[j], keyword)
            if i:
                rows.append(row)
        print(json.dumps(dict(keyword=keyword, python=sys.version,
                              platform=platform.platform(), cpu=sorted(os.sched_getaffinity(0)),
                              columns=["plain", "installed", "alternate"], cpu_ns=rows,
                              medians=list(map(statistics.median, zip(*rows))),
                              wins=sum(b > c for _, b, c in rows),
                              ratio=statistics.median(b / c for _, b, c in rows))))


if __name__ == "__main__":
    main()
