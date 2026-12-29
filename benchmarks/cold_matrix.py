"""Pass current site, candidate site, previous site and PyPy executable."""
import json
import os
import subprocess
import sys
import time

os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
program = """
import resource, time, sys
start = time.process_time_ns()
if sys.argv[1] == '1':
    import psyco
imported = time.process_time_ns()
def ratio(x, y):
    return (x + 3) / y
if sys.argv[1] == '1':
    psyco.bind(ratio)
assert ratio(17, 8) == 2.5
print(imported - start, time.process_time_ns() - start,
      resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
"""
for n in range(24):
    row = [None] * 6
    for offset in range(6):
        j = (n + offset) % 6
        exe = sys.argv[4] if j == 5 else sys.executable
        env = dict(os.environ, PYTHONHASHSEED='81', PYTHON_JIT=str(int(j == 4)),
                   PYTHONPATH=sys.argv[j + 1] if j < 3 else '')
        start = time.perf_counter_ns()
        out = subprocess.check_output(
            [exe, '-BS', '-c', program, str(int(j < 3))], env=env, timeout=10)
        elapsed = time.perf_counter_ns() - start
        imported, cpu, rss = map(int, out.split())
        row[j] = [elapsed, imported if j < 3 else None, cpu, rss]
    print(json.dumps(row), flush=True)
