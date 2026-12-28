"""Pass baseline site, candidate site and PyPy executable, in that order."""
import json
import os
from pathlib import Path
import subprocess
import sys

os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
worker = Path(__file__).with_name('alternating_calls.py')
children = []
try:
    for index, site in enumerate([sys.argv[1], sys.argv[2], '', '', '']):
        exe = sys.argv[3] if index == 4 else sys.executable
        env = dict(os.environ, PYTHONPATH=site, PYTHONHASHSEED='81',
                   PYTHON_JIT=str(int(index == 3)))
        children.append(subprocess.Popen(
            [exe, '-BS', str(worker)] + (['--bind'] if site else []),
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
    for n in range(35):
        for count in (1, 2, 3):
            row = [None] * len(children)
            for offset in range(len(children)):
                index = (n + offset) % len(children)
                child = children[index]
                print(count, file=child.stdin, flush=True)
                row[index] = float(child.stdout.readline())
            print(json.dumps([n, count, row]), flush=True)
finally:
    for child in children:
        child.stdin.close()
        child.wait()
