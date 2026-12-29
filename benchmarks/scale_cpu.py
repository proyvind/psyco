"""Pass baseline and candidate installation directories in that order."""
import json
import os
import platform
import subprocess
import sys
import time


def kernel(a, b, c):
    return (a + b) * c


def worker():
    import psyco
    proxy = psyco.proxy(kernel)
    data = {}
    for name, a, b, c in (("mixed", 2**53+1, -2**53, .5),
                          ("small", 3, -2, 2), ("wide", 2**53+1, -2**53, 2)):
        expected = kernel(a, b, c)
        for count in (30000, 300000):
            total = 0
            start = time.process_time_ns()
            for _ in range(count):
                total += proxy(a, b, c)
            elapsed = time.process_time_ns() - start
            if total != count * expected:
                raise ValueError(name)
        data[name] = elapsed / count
    print(json.dumps(data))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        worker()
    else:
        core = min(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {core})
        rows = []
        for i in range(32):
            pair = {}
            for j in (i % 2, 1 - i % 2):
                env = dict(os.environ, PYTHONPATH=os.path.abspath(sys.argv[j+1]), PYTHON_JIT="0")
                pair[j] = json.loads(subprocess.check_output(
                    [sys.executable, "-BS", __file__], env=env, timeout=8))
            rows.append([pair[0], pair[1]])
        print(json.dumps(dict(core=core, python=sys.version, platform=platform.platform(),
                              cpu_ns_per_call=rows), indent=2))
