"""Run pinned with installed baseline, parent and candidate directories."""
import json
import os
import platform
import subprocess
import sys
import time


def add(a, b=0.5):
    return a + b


def worker(mode):
    if mode != "plain":
        import psyco
        code = add.__code__
        psyco.bind(add)
        if add.__code__ is code:
            raise RuntimeError("not bound")
    samples = []
    for call in (lambda: add(2, 0.5), lambda: add(2), lambda: add(2, b=0.5)):
        for n in (100, 15000):
            start = time.process_time_ns()
            total = 0
            for _ in range(n):
                total += call()
            elapsed = time.process_time_ns() - start
            if total != 2.5 * n:
                raise RuntimeError(total)
        samples.append(elapsed / n)
    print(json.dumps(samples))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        worker(sys.argv[1])
    else:
        baseline, parent, candidate = sys.argv[1:]
        modes = ["plain", baseline, parent, candidate]
        rows = []
        for i in range(32):
            order = modes[i % 4:] + modes[:i % 4]
            rows.append({m: json.loads(subprocess.check_output(
                [sys.executable, "-BS", __file__, m], timeout=15,
                env=dict(os.environ, PYTHONPATH=m, PYTHONHASHSEED="0")))
                for m in order})
        print(json.dumps(dict(python=sys.version, platform=platform.platform(),
                              cpu=sorted(os.sched_getaffinity(0)), modes=modes,
                              units="CPU ns per iteration including lambda",
                              columns=["positional", "default", "keyword"], rows=rows)))
