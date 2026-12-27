"""Repeat the warm controls for the frame startup study in balanced order."""
import argparse
import json
import os
from pathlib import Path

from run import execute, install_shutdown_handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="controls config in the experiment directory")
    parser.add_argument("tested", help="tested engine name")
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpu", required=True, type=int)
    parser.add_argument("--focused", action="store_true")
    args = parser.parse_args()
    engines = json.loads(args.config.read_text())
    base = "Integrated devel PGO"
    names = [base, args.tested]
    workloads = "keyword-dispatch-varying,float-loop"
    if args.focused:
        names.append("Same-binary overlay")
    else:
        workloads += ",richards,bitmix,negative-divisor-mixed-varying,average-1000"
    if len(set(names)) != len(names) or not all(n in engines for n in names):
        parser.error("expected distinct, configured engine names")
    workspace = args.config.resolve().parent / "controls"
    if not (workspace / "richards_source.py").exists():
        parser.error("prepare the controls directory with run.py first")
    worker = Path(__file__).resolve().parents[1] / "worker.py"
    env = dict(os.environ, PYTHON_JIT="0", PYTHONHASHSEED="1",
               PSYCO_BENCHMARK_WORKSPACE=str(workspace), PSYCO_BENCHMARK_VARYING="1",
               PSYCO_BENCHMARK_NEGATIVE_DIVISOR="1", PSYCO_BENCHMARK_WORKLOADS=workloads,
               PSYCO_BENCHMARK_WARM_SECONDS="0.25" if args.focused else "0.06",
               PSYCO_BENCHMARK_WARM_BATCHES="100" if args.focused else "20")
    with args.output.open("x") as output:
        for trial in range(15 if args.focused else 20):
            shift = trial % len(names)
            expected = None
            for engine in names[shift:] + names[:shift]:
                cfg = engines[engine]
                row = execute([*cfg["command"], str(worker), "psyco"],
                              dict(env, PYTHONPATH=cfg["pythonpath"]),
                              workspace.parent, args.cpu, 12)
                if row["rc"] != 0:
                    raise RuntimeError((engine, row["rc"], row["stderr"][-400:]))
                row["results"] = json.loads(row.pop("stdout"))
                row.pop("stderr", None)
                results = {k: v["result"] for k, v in row["results"]["data"].items()}
                if set(results) != set(workloads.split(",")) or (
                        expected is not None and expected != results):
                    raise ValueError("missing workload or result mismatch")
                expected = results
                row.update(engine=engine, round=trial + 1)
                output.write(json.dumps(row) + "\n")
                output.flush()


if __name__ == "__main__":
    install_shutdown_handler()
    main()
