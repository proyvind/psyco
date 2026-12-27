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

fn = both if sys.argv[1] == 'and' else either
before = 'dis' in sys.modules
start = time.perf_counter_ns()
plan = lower_frame(fn.__code__)
elapsed = time.perf_counter_ns() - start
assert plan == ('read_fields', (('ready', 4 if fn is both else 2), ('waiting', 0)), None)
print(json.dumps({'internal_seconds': elapsed / 1e9, 'dis_before': before,
                  'dis_after': 'dis' in sys.modules, 'plan': plan}))
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engines", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpu", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=25)
    args = parser.parse_args()
    configs = json.loads(args.engines.read_text())
    engines = [(key, config) for key, config in configs.items()
               if key.startswith(("Psyco3 candidate 3.15", "Psyco3 previous 3.15"))]
    assert len(engines) == 4
    os.sched_setaffinity(0, {args.cpu})
    rng = random.Random(20261227)
    with args.output.open("x") as output:
        for round_number in range(1, args.rounds + 1):
            queue = [(name, config, operation) for name, config in engines for operation in ("and", "or")]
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
                    assert row["dis_after"] == name.startswith("Psyco3 previous")
                else:
                    row["error"] = result.stderr
                output.write(json.dumps(row) + "\n")
                output.flush()


if __name__ == "__main__":
    main()
