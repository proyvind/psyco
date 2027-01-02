"""PYTHONPATH=NEW taskset -c 0 python opt_out_lifetime.py OLD

Compare portable adapters sharing the same native backend. Use this only
when the native implementation and other imported modules are unchanged.
"""
import gc
import importlib.util
import json
import os
from pathlib import Path
import platform
import random
import statistics
import sys
import time

from psyco import portable_api as new


def add(a, b=0.5):
    return a + b


def calls(fn):
    return lambda: fn(2, .5), lambda: fn(2), lambda: fn(2, b=.5)


def timed(call):
    start = time.process_time_ns()
    total = 0
    for _ in range(1500):
        total += call()
    elapsed = time.process_time_ns() - start
    if total != 3750:
        raise ValueError(total)
    return elapsed / 1500


def main():
    spec = importlib.util.spec_from_file_location(
        "psyco.previous", Path(sys.argv[1]) / "psyco/portable_api.py")
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    engines = (old, new)
    if any(api._specialize(add) is None for api in engines):
        raise RuntimeError("expected specialization")
    workloads = [calls(add), calls(old.proxy(add)), calls(new.proxy(add))]
    rng = random.Random(104)
    data = {}
    for state in ("fresh", "active", "collected"):
        if state == "active":
            code = timed.__code__.replace()
            for api in engines:
                api.cannotcompile(code)
        elif state == "collected":
            del code
            gc.collect()
        if any(bool(api._disabled) != (state == "active") for api in engines):
            raise RuntimeError(state)
        for k, name in enumerate(("positional", "default", "keyword")):
            for group in workloads:
                timed(group[k])
            samples = []
            for _ in range(61):
                order = [0, 1, 2]
                rng.shuffle(order)
                row = [[], [], []]
                for j in order + order[::-1]:
                    row[j].append(timed(workloads[j][k]))
                samples.append(row)
            ratios = [sum(r[1]) / sum(r[2]) for r in samples]
            series = [[statistics.mean(r[j]) for r in samples] for j in range(3)]
            medians = list(map(statistics.median, series))
            data[state + "_" + name] = dict(
                samples=samples, median=medians, stdev=list(map(statistics.stdev, series)),
                rank=sorted(range(3), key=medians.__getitem__),
                paired=statistics.median(ratios), wins=sum(x > 1 for x in ratios))
    print(json.dumps(dict(cpu=sorted(os.sched_getaffinity(0)), python=sys.version,
                          platform=platform.platform(), gc=gc.isenabled(),
                          units="CPU ns per call including lambda",
                          engines=["CPython", "previous", "new"],
                          geomean=statistics.geometric_mean(x["paired"] for x in data.values()),
                          results=data)))


if __name__ == "__main__":
    main()
