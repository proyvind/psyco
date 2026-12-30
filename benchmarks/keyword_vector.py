"""Pass baseline and candidate installation roots. Run on a pinned CPU."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import time


def mix(a, b, c, d):
    return a + b + c + d


def load(name, root):
    path = Path(root) / 'psyco' / '__init__.py'
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def measure(fn, mode):
    start = time.process_time_ns()
    if mode == 'ordered':
        total = sum(fn(a=1, b=2, c=3, d=4) for _ in range(20000))
    elif mode == 'reverse':
        total = sum(fn(d=4, c=3, b=2, a=1) for _ in range(20000))
    else:
        total = sum(fn(1, 2, 3, 4) for _ in range(20000))
    elapsed = time.process_time_ns() - start
    if total != 200000:
        raise ValueError(total)
    return elapsed / 20000


if __name__ == '__main__':
    mods = [load('prior', sys.argv[1]), load('trial', sys.argv[2])]
    for kind in ('compiled', 'proxy'):
        funcs = [mix] + [m.portable_api._specialize(mix) if kind == 'compiled'
                         else m.proxy(mix) for m in mods]
        for mode in ('ordered', 'reverse', 'positional'):
            rows = []
            for i in range(33):
                row = [0] * 3
                for j in (i % 3, (i + 1) % 3, (i + 2) % 3):
                    row[j] = measure(funcs[j], mode)
                if i >= 3:
                    rows.append(row)
            print(json.dumps(dict(kind=kind, mode=mode, python=sys.version,
                                  cpu=sorted(os.sched_getaffinity(0)),
                                  columns=['plain', 'prior', 'trial'], cpu_ns=rows)))
