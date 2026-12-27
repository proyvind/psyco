"""Interleave fresh Richards table lookups on a fixed CPU."""
import argparse
import json
import os
from pathlib import Path
import random

from run import execute, install_shutdown_handler, prepare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--cpu", required=True, type=int)
    parser.add_argument("--rounds", default=25, type=int)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    engines = json.loads(args.config.read_text())
    workspace = args.workspace.resolve()
    workspace.mkdir(exist_ok=True, parents=True)
    prepare(workspace)
    install_shutdown_handler()
    worker = Path(__file__).with_name("guarded_index_cold.py").resolve()
    with args.output.open("x") as output:
        for round_number in range(1, args.rounds + 1):
            order = list(engines)
            random.Random(20261227 + round_number).shuffle(order)
            for name in order:
                config = engines[name]
                paths = [config.get("pythonpath"), str(workspace)]
                env = dict(os.environ, PYTHON_JIT=str(config.get("jit", 0)), PYTHONHASHSEED="1",
                           PYTHONPATH=os.pathsep.join(filter(None, paths)))
                result = execute([*config["command"], str(worker), config["mode"]],
                                 env, workspace, args.cpu, 6)
                row = {key: result[key] for key in (
                    "rc", "timed_out", "wall_seconds", "sampled_peak_rss_kib",
                    "user_cpu_seconds", "system_cpu_seconds")}
                row.update(round=round_number, engine=name)
                if row["rc"] == 0:
                    row.update(json.loads(result["stdout"]))
                else:
                    print(name, result["stderr"])
                output.write(json.dumps(row) + "\n")
                output.flush()


if __name__ == "__main__":
    main()
