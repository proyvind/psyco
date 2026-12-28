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
                 comprehensions=2, coroutines=1, decimal_pi=1, deepcopy=1,
                 generators=1, json_dumps=1, meteor_contest=1, regex_effbot=1,
                 pathlib=1, logging=256, xml_etree=1, gc_traversal=1)


def instrument(backend, output):
    import dis
    from pyperf._worker import WorkerTask
    measure = WorkerTask.compute_warmups_values

    def measured(task):
        backend._diagnostics(True)
        try:
            return measure(task)
        finally:
            stats = backend._diagnostics(False)
            stats["object_exits"] = {dis.opname[op]: n for op, n in stats["object_exits"].items()}
            if "binary_exits" in stats:
                stats["binary_exits"] = {dis._nb_ops[op][1]: n for op, n in stats["binary_exits"].items()}
            Path(output).write_text(json.dumps(stats))
    WorkerTask.compute_warmups_values = measured


def worker(engine, name, output, *diagnostic):
    import importlib.metadata
    import types
    import pyperf
    source = importlib.metadata.distribution("pyperformance").locate_file(
        f"pyperformance/data-files/benchmarks/bm_{name}/run_benchmark.py")
    sys.path.insert(0, str(source.parent))
    sys.argv = [str(source), "--worker", "--worker-task", "0", "--loops", str(WORKLOADS[name]),
                "--warmups", "1", "--values", "3", "-o", output]
    main = types.ModuleType("__main__")
    main.__file__ = str(source)
    main.__package__ = ""
    main.__cached__ = None
    if engine == "cinderx":
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError("CinderX JIT is unavailable")
        jit.auto()
    elif engine != "python":
        import psyco
        if diagnostic:
            instrument(psyco._psyco, diagnostic[0])
        if engine == "scoped":
            psyco.profile(module=main)
        else:
            psyco.full()
    previous = sys.modules["__main__"]
    sys.modules["__main__"] = main
    try:
        exec(compile(source.read_bytes(), str(source), "exec"), vars(main))
    finally:
        sys.modules["__main__"] = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processes", default=3, type=int)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--engine", nargs="+", default=["python", "psyco"])
    parser.add_argument("--bench", nargs="+", choices=WORKLOADS, default=list(WORKLOADS))
    parser.add_argument("--diagnostics", action="store_true",
                        help="collect CPython 3.15 GIL frame statistics during warmup and samples")
    args = parser.parse_args()
    if args.diagnostics and "cinderx" in args.engine:
        parser.error("--diagnostics requires Psyco frame counters")
    if args.processes < 1:
        parser.error("expected a positive process count")
    os.sched_setaffinity(0, {args.cpu})
    initial_order = {name: i for i, name in enumerate(args.bench)}
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp, "worker.json")
        for rep in range(args.processes):
            names = list(args.bench)
            random.Random(73 + rep).shuffle(names)
            for name in names:
                # Rotate each workload independently of its shuffled position.
                order = (rep + initial_order[name]) % len(args.engine)
                engines = args.engine[order:] + args.engine[:order]
                for position, engine in enumerate(engines):
                    env = dict(os.environ, PYTHON_JIT="0", PYTHONHASHSEED="1")
                    # Optional isolated installations for a revision comparison.
                    path = env.get("BENCH_" + engine.upper())
                    if path:
                        env["PYTHONPATH"] = os.pathsep.join([path, env.get("PYTHONPATH", "")])
                    cmd = [sys.executable, *(["-S"] if sys.flags.no_site else []), __file__, "--worker", engine, name, str(output)]
                    diagnostic = Path(tmp, "diagnostic.json")
                    if args.diagnostics and engine != "python":
                        cmd.append(str(diagnostic))
                    subprocess.run(cmd, env=env, check=True, stdout=subprocess.DEVNULL)
                    run = json.loads(output.read_text())["benchmarks"][0]["runs"][-1]
                    output.unlink()
                    record = dict(workload=name, process=rep, engine=engine, engine_position=position,
                                  samples=run["values"], median=statistics.median(run["values"]))
                    if diagnostic.exists():
                        record["diagnostics"] = json.loads(diagnostic.read_text())
                        diagnostic.unlink()
                    print(json.dumps(record), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(*sys.argv[2:])
    else:
        main()
