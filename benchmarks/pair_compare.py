"""Run with two installed Psyco directories, baseline first. Set PYTHON_JIT=0."""
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys

baseline, candidate, *others = sys.argv[1:]
os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
worker = Path(__file__).with_name("binary_map.py")
if len(others) > 2:
    raise SystemExit("Pass up to two extra Python 3 interpreters")
orders = list(itertools.permutations(range(3 + len(others))))
if others:
    import random
    random.Random(820).shuffle(orders)
processes = []
try:
    for python, site in ([(sys.executable, p) for p in (baseline, candidate, "")] +
                         [(p, "") for p in others]):
        processes.append(subprocess.Popen(
            [python, "-BS", str(worker)] + (["--bind"] if site else []),
            env=dict(os.environ, PYTHONPATH=site),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
    for n in range(36):
        for k in range(6):
            row = [None] * len(processes)
            for j in orders[n % len(orders)]:
                proc = processes[j]
                print(k, file=proc.stdin, flush=True)
                row[j] = float(proc.stdout.readline())
            print(json.dumps([n, k, row]), flush=True)
finally:
    for proc in processes:
        proc.stdin.close()
        proc.wait()
