"""Run installed pyperformance manifest entries in matched external processes.

This is a fixed-loop exploratory grid, not a substitute for calibrated
pyperformance runs. Each worker runs the installed, unmodified benchmark
script with its manifest's extra options. No dependency installation occurs.
"""
import argparse
import builtins
import json
import os
from pathlib import Path
import random
import statistics
import sys
import tempfile

from run import execute, install_shutdown_handler


def manifest():
    from pyperformance._manifest import load_manifest
    return {b.name: b for b in load_manifest(None).benchmarks}


def worker(engine, name, output, loops, task, mp_start=None):
    if mp_start is not None:
        import multiprocessing
        multiprocessing.set_start_method(mp_start)
    import types
    import pyperf
    bench = manifest()[name]
    version = ".".join(map(str, sys.version_info[:3]))
    if version not in bench.python:
        raise RuntimeError("benchmark excludes Python " + version)
    source = Path(bench.runscript)
    sys.path.insert(0, str(source.parent))
    sys.argv = [str(source), "--worker", "--worker-task", str(task),
                "--loops", str(loops), "--warmups", "1", "--values", "3",
                "-o", output, *bench.extra_opts]
    main = types.ModuleType("__main__")
    main.__file__ = str(source)
    main.__package__ = ""
    main.__cached__ = None
    main.__builtins__ = builtins  # Match the globals of a script run by Python.
    if engine == "cinderx":
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError("CinderX JIT is unavailable")
        jit.auto()
    elif engine == "psyco":
        import psyco
        psyco.profile(module=main)
    elif engine != "plain":
        raise ValueError("not an unmodified Python engine")
    previous = sys.modules["__main__"]
    sys.modules["__main__"] = main
    try:
        exec(compile(source.read_bytes(), str(source), "exec"), vars(main))
    finally:
        sys.modules["__main__"] = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dependencies", type=Path,
                        help="shared installed pure-Python benchmark dependencies")
    parser.add_argument("--cpu", required=True, type=int)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--workloads", nargs="+", required=True)
    parser.add_argument("--loops", type=int, default=1)
    parser.add_argument("--task", type=int, default=0,
                        help="worker-task index for scripts with multiple benchmark tasks")
    parser.add_argument("--mp-start", choices=("spawn", "forkserver", "fork"),
                        help="explicit multiprocessing context for a separate comparison")
    args = parser.parse_args()
    if args.rounds < 1 or args.loops < 1 or args.timeout <= 0 or args.task < 0:
        parser.error("invalid round, loop, timeout or task count")
    entries = manifest()
    if any(name not in entries for name in args.workloads):
        parser.error("unknown manifest benchmark")
    configs = json.loads(args.config.read_text())
    if any(c.get("mode", "plain") not in ("plain", "psyco", "cinderx")
           for c in configs.values()):
        parser.error("use only compatible unmodified Python engines")
    with args.output.open("x") as ledger, tempfile.TemporaryDirectory() as work:
        work = Path(work)
        for trial in range(args.rounds):
            jobs = [(name, engine) for name in args.workloads for engine in configs]
            random.Random(20261227 + trial).shuffle(jobs)
            for name, engine in jobs:
                cfg = configs[engine]
                env = dict(os.environ, PYTHONHASHSEED="1", PYTHON_JIT=str(cfg.get("jit", 0)),
                           OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
                env.pop("PYTHONPATH", None)
                paths = [cfg.get("pythonpath"), str(args.dependencies.resolve()) if args.dependencies else None]
                if any(paths):
                    env["PYTHONPATH"] = os.pathsep.join(filter(None, paths))
                output = work / "worker.json"
                output.unlink(missing_ok=True)
                command = [*cfg["command"], str(Path(__file__).resolve()), "--worker",
                           cfg.get("mode", "plain"), name, str(output), str(args.loops), str(args.task)]
                if args.mp_start is not None:
                    command.append(args.mp_start)
                row = dict(engine=engine, workload=name, round=trial + 1,
                           task=args.task, loops=args.loops)
                if args.mp_start is not None:
                    row["mp_start"] = args.mp_start
                try:
                    r = execute(command, env, work, args.cpu, args.timeout)
                    row.update(rc=r["rc"], wall_seconds=r["wall_seconds"],
                               sampled_peak_rss_kib=r["sampled_peak_rss_kib"],
                               timed_out=r["timed_out"], user_cpu_seconds=r["user_cpu_seconds"],
                               system_cpu_seconds=r["system_cpu_seconds"])
                    if r["rc"] == 0 and output.exists():
                        result = json.loads(output.read_text())
                        benchmark = result["benchmarks"][0]
                        run = benchmark["runs"][-1]
                        row["actual_name"] = benchmark.get("metadata", {}).get("name") or result.get("metadata", {}).get("name")
                        row["samples_seconds"] = run["values"]
                        row["median_seconds"] = statistics.median(run["values"])
                    else:
                        row["error"] = r["stderr"] or "worker produced no data"
                except (OSError, ValueError, KeyError, IndexError) as e:
                    row["error"] = str(e)
                ledger.write(json.dumps(row) + "\n")
                ledger.flush()
                print(name, engine, "OK" if "median_seconds" in row else "FAIL", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(*sys.argv[2:5], *map(int, sys.argv[5:7]), *sys.argv[7:])
    else:
        install_shutdown_handler()
        main()
