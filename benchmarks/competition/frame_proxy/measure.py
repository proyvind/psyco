import argparse
import json
import os
from pathlib import Path
import random
import sys

from run import execute, install_shutdown_handler


def main():
    parser = argparse.ArgumentParser(description="Interleave cold and warm Psyco proxy creation.")
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rounds", type=int, default=25)
    parser.add_argument("--cpu", type=int, required=True)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("positive rounds required")
    engines = json.loads(args.config.read_text())
    worker = Path(__file__).resolve().with_name("worker.py")
    install_shutdown_handler()
    with args.output.open("x") as output:
        for trial in range(1, args.rounds + 1):
            order = list(engines)
            random.Random(20261227 + trial).shuffle(order)
            for name in order:
                env = dict(os.environ, PYTHON_JIT="0", PYTHONHASHSEED="1", PYTHONPATH=engines[name])
                measurement = execute(
                    [sys.executable, "-S", str(worker)], env, args.output.resolve().parent, args.cpu, 8)
                row = {key: measurement[key] for key in (
                    "rc", "timed_out", "wall_seconds", "sampled_peak_rss_kib",
                    "user_cpu_seconds", "system_cpu_seconds")}
                row.update(engine=name, round=trial)
                if row["rc"] == 0:
                    row.update(json.loads(measurement["stdout"]))
                else:
                    print(name, measurement["stderr"], file=sys.stderr)
                output.write(json.dumps(row) + "\n")
                output.flush()


if __name__ == "__main__":
    main()
