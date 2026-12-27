"""Measure the cold field lowering path in independent, interleaved workers."""
import argparse
import json
import os
import random
import subprocess
from pathlib import Path


WORKER = """
import json
import sys
import time
from psyco.fields import lower_frame

def both(row):
    return row.ready and row.waiting

def either(row):
    return row.ready or row.waiting

def waiting(row):
    return row.ready or (not row.waiting and row.marker)

def runnable(row):
    return row.ready and row.waiting and not row.marker

def update(row):
    row.ready = True
    row.waiting = False
    row.marker = None
    return row

def reset(row):
    row.ready = False
    row.ready = True

workloads = {
    'and': (both, ('read_fields', (('ready', 4), ('waiting', 0)), None)),
    'or': (either, ('read_fields', (('ready', 2), ('waiting', 0)), None)),
    'waiting': (waiting, ('read_fields', (('ready', 2), ('waiting', 5), ('marker', 0)), None)),
    'runnable': (runnable, ('read_fields', (('ready', 4), ('waiting', 4), ('marker', 1)), None)),
    'write-return-self': (
        update, ('write_fields', (('ready', True), ('waiting', False), ('marker', None)), True)),
    'write-return-none': (reset, ('write_fields', (('ready', False), ('ready', True)), False)),
}
fn, expected = workloads[sys.argv[1]]
before = 'dis' in sys.modules
start = time.perf_counter_ns()
plan = lower_frame(fn.__code__)
elapsed = time.perf_counter_ns() - start
assert plan == expected
print(json.dumps({'internal_seconds': elapsed / 1e9, 'dis_before': before,
                  'dis_after': 'dis' in sys.modules, 'plan': plan}))
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engines", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpu", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=25)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--writes", action="store_true", help="measure two constant-store shapes")
    group.add_argument("--triples", action="store_true", help="measure two three-field predicates")
    args = parser.parse_args()
    configs = json.loads(args.engines.read_text())
    engines = [(key, config) for key, config in configs.items()
               if key.startswith(("Psyco3 candidate 3.15", "Psyco3 previous 3.15"))]
    assert len(engines) == 4
    os.sched_setaffinity(0, {args.cpu})
    rng = random.Random(20261227)
    operations = ("write-return-self", "write-return-none") if args.writes else ("and", "or")
    if args.triples:
        operations = ("waiting", "runnable")
    with args.output.open("x") as output:
        for round_number in range(1, args.rounds + 1):
            queue = [(name, config, operation) for name, config in engines for operation in operations]
            rng.shuffle(queue)
            for name, config, operation in queue:
                env = {**os.environ, "PYTHONPATH": config["pythonpath"], "PYTHON_JIT": str(config["jit"]),
                       "PYTHONHASHSEED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
                result = subprocess.run([*config["command"], "-c", WORKER, operation],
                                        env=env, text=True, capture_output=True, timeout=6)
                row = {"engine": name, "phase": "lower-" + operation, "round": round_number,
                       "rc": result.returncode}
                if result.returncode == 0:
                    row.update(json.loads(result.stdout))
                    assert not row["dis_before"]
                else:
                    row["error"] = result.stderr
                output.write(json.dumps(row) + "\n")
                output.flush()


if __name__ == "__main__":
    main()
