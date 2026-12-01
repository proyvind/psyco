"""Run unmodified pyperformance workers with CPython or automatic Psyco."""

import argparse
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile

# The unpack benchmark times 400 very small operations per loop.
WORKLOADS = dict(richards=2, deltablue=1, chaos=1, float=1, nbody=1,
                 fannkuch=1, nqueens=1, spectral_norm=1, json_loads=8,
                 pidigits=1, hexiom=1, raytrace=1, unpack_sequence=2048,
                 comprehensions=2)


def worker(engine, name, output):
    import importlib.metadata
    import runpy
    import pyperf
    source = importlib.metadata.distribution("pyperformance").locate_file(
        f"pyperformance/data-files/benchmarks/bm_{name}/run_benchmark.py")
    sys.path.insert(0, str(source.parent))
    sys.argv = [str(source), "--worker", "--worker-task", "0", "--loops", str(WORKLOADS[name]),
                "--warmups", "1", "--values", "3", "-o", output]
    if engine != "python":
        import psyco
        psyco.full()
    runpy.run_path(str(source), run_name="__main__")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processes", default=3, type=int)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--engine", nargs="+", default=["python", "psyco"])
    parser.add_argument("--bench", nargs="+", choices=WORKLOADS, default=list(WORKLOADS))
    args = parser.parse_args()
    if args.processes < 1:
        parser.error("expected a positive process count")
    os.sched_setaffinity(0, {args.cpu})
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp, "worker.json")
        for rep in range(args.processes):
            names = list(args.bench)
            random.Random(73 + rep).shuffle(names)
            for i, name in enumerate(names):
                order = (rep + i) % len(args.engine)
                for engine in args.engine[order:] + args.engine[:order]:
                    env = dict(os.environ, PYTHON_JIT="0", PYTHONHASHSEED="1")
                    # Optional isolated installations for a revision comparison.
                    path = env.get("BENCH_" + engine.upper())
                    if path:
                        env["PYTHONPATH"] = os.pathsep.join([path, env.get("PYTHONPATH", "")])
                    cmd = [sys.executable, *(["-S"] if sys.flags.no_site else []), __file__, "--worker", engine, name, str(output)]
                    subprocess.run(cmd, env=env, check=True, stdout=subprocess.DEVNULL)
                    run = json.loads(output.read_text())["benchmarks"][0]["runs"][-1]
                    output.unlink()
                    print(json.dumps(dict(workload=name, process=rep, engine=engine,
                                          samples=run["values"], median=statistics.median(run["values"]))),
                          flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(*sys.argv[2:])
    else:
        main()
