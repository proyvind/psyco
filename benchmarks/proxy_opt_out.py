"""Run with taskset -c CPU python proxy_opt_out.py BASE_DIR NEW_DIR ..."""
import gc
import json
import os
import platform
import subprocess
import sys
import time


def add(a, b=0.5):
    return a + b


def measure(fn):
    results = []
    for call in (lambda: fn(2, 0.5), lambda: fn(2), lambda: fn(2, b=0.5)):
        for count in (1000, 20000):
            total = 0
            start = time.process_time_ns()
            for _ in range(count):
                total += call()
            elapsed = time.process_time_ns() - start
            if total != 2.5 * count:
                raise ValueError(total)
        results.append(elapsed / count)
    return results


def worker(mode):
    if mode == "plain":
        print(json.dumps(measure(add) + measure(add)))
        return
    import psyco
    from psyco import portable_api
    if portable_api._specialize(add) is None:
        raise RuntimeError("expected a specialized adder")
    proxy = psyco.proxy(add)
    before = measure(proxy)
    psyco.cannotcompile(measure)
    print(json.dumps(before + measure(proxy)))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        worker(sys.argv[1])
    else:
        modes = ["plain", *sys.argv[1:]]
        rows = []
        for i in range(6 * len(modes)):
            offset = i % len(modes)
            order = modes[offset:] + modes[:offset]
            if (i // len(modes)) % 2:
                order.reverse()
            rows.append({mode: json.loads(subprocess.check_output(
                [sys.executable, "-BS", __file__, mode], timeout=15,
                env=dict(os.environ, PYTHONPATH=mode, PYTHONHASHSEED="0")))
                for mode in order})
        print(json.dumps(dict(python=sys.version, platform=platform.platform(),
                              cpu=sorted(os.sched_getaffinity(0)), gc=gc.isenabled(),
                              units="CPU ns per iteration including lambda",
                              columns=["positional", "default", "keyword",
                                       "after_positional", "after_default", "after_keyword"],
                              rows=rows)))
