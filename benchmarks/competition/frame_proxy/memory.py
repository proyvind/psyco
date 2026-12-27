"""Measure Python allocations retained by many live proxies, outside timing runs."""
import argparse
import json
import os
from pathlib import Path
import random
import sys

from run import execute, install_shutdown_handler


PROBE = """
import gc
import json
import tracemalloc
import psyco


def ratio(x, y):
    return x / y


# Exclude one-time lazy imports from the steady-state allocation profile.
proxy = psyco.proxy
assert psyco.unproxy(proxy(ratio)) is ratio
gc.collect()
tracemalloc.start()
before = tracemalloc.take_snapshot()
tracemalloc.reset_peak()
items = [proxy(ratio) for _ in range(2048)]
current, peak = tracemalloc.get_traced_memory()
after = tracemalloc.take_snapshot()
assert all(psyco.unproxy(item) is ratio for item in items)
assert items[0](9, 2) == 4.5
diff = after.compare_to(before, 'filename')
print(json.dumps(dict(proxies=len(items), net_blocks=sum(s.count_diff for s in diff),
                      net_bytes=sum(s.size_diff for s in diff),
                      current_bytes=current, peak_bytes=peak)))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--cpu", type=int, required=True)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("positive rounds required")
    engines = json.loads(args.config.read_text())
    with args.output.open("x") as output:
        for trial in range(1, args.rounds + 1):
            names = list(engines)
            random.Random(20261227 + trial).shuffle(names)
            for name in names:
                env = dict(os.environ, PYTHONPATH=engines[name], PYTHON_JIT="0", PYTHONHASHSEED="1")
                result = execute([sys.executable, "-S", "-c", PROBE], env,
                                 args.output.resolve().parent, args.cpu, 15)
                if result["rc"] != 0:
                    raise RuntimeError((name, result["rc"], result["stderr"][-400:]))
                row = json.loads(result["stdout"])
                row.update(engine=name, round=trial, sampled_peak_rss_kib=result["sampled_peak_rss_kib"])
                output.write(json.dumps(row) + "\n")
                output.flush()


if __name__ == "__main__":
    install_shutdown_handler()
    main()
