"""Compare warm Psyco revisions with CinderX and CPython on one Linux CPU.

Run with CPython 3.15 and four isolated target directories:
BENCH_OLD and BENCH_NEW contain the two Psyco installations; BENCH_CINDERX
contains CinderX and BENCH_DEPS contains pyperformance and its dependencies.
Run python -S benchmarks/compare_cinderx.py to write the raw times to JSON.
"""

import argparse
from collections import Counter
import csv
import gc
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time
import timeit

from native_loops import arithmetic, chained_bounds, checksum, countdown, stride_two


def float_product(x):
    return (x - 0.5) * (x + 0.5)


def sum_items(values):
    result = 0
    for value in values:
        result += value
    return result


WORK = (
    (countdown, 1000, 0, 8000),
    (stride_two, 1000, 0, 13000),
    (checksum, 1000, 8, 3500),
    (chained_bounds, 1000, 529, 2500),
    (arithmetic, 17, 280, 600000),
    (float_product, 4.5, 20.0, 600000),
    (sum_items, tuple(range(1000)), 499500, 3000),
)
ENGINES = ("python", "old", "new", "cinderx")
ORDER = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))


def micro(psyco, jit, engine, index):
    if jit:
        jit.auto()
    rows = {}
    work = list(WORK)
    random.Random(5299 + index).shuffle(work)
    for fn, arg, expected, calls in work:
        target = psyco.proxy(fn) if psyco else fn
        timer = timeit.Timer("target(arg)", globals={"target": target, "arg": arg})
        if jit:
            jit.jit_suppress(timer.inner)
        for _ in range(2048):
            value = target(arg)
            assert type(value) is type(expected) and value == expected
        if jit:
            jit.wait_for_background_compiles()
            assert jit.is_jit_compiled(fn)
        before = psyco._psyco.native_stats()[1] if psyco else None
        samples = [t * 1e9 / calls for t in timer.repeat(3, calls)]
        entries = psyco._psyco.native_stats()[1] - before if psyco else None
        if psyco:
            from psyco.compiler import lower
            specializes = fn is not sum_items or engine == "new" or lower(fn.__code__) is not None
            assert (entries >= 0.98 * 3 * calls if specializes else entries == 0)
        if jit:
            assert jit.is_jit_compiled(fn) and not jit.is_jit_compiled(timer.inner)
        rows[fn.__name__] = dict(samples_ns=samples, calls=calls, native_entries=entries)
    return rows


def load_richards():
    dist = importlib.metadata.distribution("pyperformance")
    assert dist.version == "1.14.0"
    path = dist.locate_file("pyperformance/data-files/benchmarks/bm_richards/run_benchmark.py")
    spec = importlib.util.spec_from_file_location("richards_bench", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def richards(psyco, jit):
    mod = load_richards()
    runner = mod.Richards()
    if psyco:
        psyco.full()
    if jit:
        jit.auto()
    method_count = getattr(psyco._psyco, "_method_entries", None) if psyco else None
    samples, entries, method_entries = [], [], []
    for i in range(6):
        mod.taskWorkArea = mod.TaskWorkArea()
        gc.collect()
        if jit:
            jit.wait_for_background_compiles()
        before = psyco._psyco.native_stats()[1] if psyco else None
        methods_before = method_count() if method_count else 0
        start = time.perf_counter_ns()
        ok = runner.run(1)
        delta = time.perf_counter_ns() - start
        after = psyco._psyco.native_stats()[1] if psyco else None
        assert ok and (mod.taskWorkArea.holdCount, mod.taskWorkArea.qpktCount) == (9297, 23246)
        if i >= 3:
            samples.append(delta)
            if psyco:
                entries.append(after - before)
            if method_count:
                method_entries.append(method_count() - methods_before)
    if psyco:
        psyco.stop()
    if method_count:
        assert min(entries) > 0, "no complete native Richards calls"
    compiled = []
    if jit:
        jit.wait_for_background_compiles()
        compiled = sorted(f.__qualname__ for f in jit.get_compiled_functions() if f.__module__ == mod.__name__)
        assert compiled
    return {"richards": dict(samples_ns=samples, calls=1, native_entries=entries, method_prefixes=method_entries, compiled=compiled)}


def richards_coverage(output):
    import psyco

    mod = load_richards()
    runner = mod.Richards()
    calls = Counter()

    def count(frame, event, arg):
        if event == "call" and frame.f_globals is mod.__dict__:
            calls[frame.f_code] += 1

    def iteration():
        assert runner.run(1)
        assert (mod.taskWorkArea.holdCount, mod.taskWorkArea.qpktCount) == (9297, 23246)

    mod.taskWorkArea = mod.TaskWorkArea()
    sys.setprofile(count)
    try:
        iteration()
    finally:
        sys.setprofile(None)

    # Bind one function at a time, so nested calls cannot inflate its counter.
    with output.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("function", "python_calls", "backend", "complete", "partial"))
        for code, n in calls.most_common():
            fn = mod
            for part in code.co_qualname.split("."):
                fn = getattr(fn, part)
            psyco.bind(fn)
            try:
                mod.taskWorkArea = mod.TaskWorkArea()
                iteration()
                mod.taskWorkArea = mod.TaskWorkArea()
                before = psyco._psyco.native_stats()[1]
                prefixes = psyco._psyco._method_entries()
                iteration()
                writer.writerow((code.co_qualname, n, psyco._psyco._code_backend(fn.__code__),
                                 psyco._psyco.native_stats()[1] - before,
                                 psyco._psyco._method_entries() - prefixes))
            finally:
                psyco.unbind(fn)


def worker(engine, group, index):
    psyco = jit = None
    if engine in ("old", "new"):
        import psyco
        assert Path(psyco.__file__).resolve().is_relative_to(Path(os.environ["BENCH_" + engine.upper()]).resolve())
        assert hasattr(psyco._psyco, "_set_compiler")
    if engine == "cinderx":
        import cinderx
        import cinderx.jit as jit
        assert importlib.metadata.version("cinderx") == "2026.11.23.0"
        assert cinderx.is_initialized() and jit.is_enabled()
    assert not sys._jit.is_enabled() and sys._is_gil_enabled()
    rows = micro(psyco, jit, engine, index) if group == "micro" else richards(psyco, jit)
    assert ("psyco" in sys.modules) == (psyco is not None)
    assert ("cinderx" in sys.modules) == (jit is not None)
    return dict(engine=engine, group=group, round=index, rows=rows, python=sys.version,
                affinity=sorted(os.sched_getaffinity(0)))


def run(rounds, output):
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    records = []
    for i in range(rounds):
        for group in (("micro", "richards") if i % 2 == 0 else ("richards", "micro")):
            for slot in ORDER[(i + 2 * (group == "richards")) % 4]:
                engine = ENGINES[slot]
                paths = [os.environ["BENCH_DEPS"]]
                if engine != "python":
                    paths.append(os.environ["BENCH_" + engine.upper()])
                env = dict(os.environ, PYTHONHASHSEED="1", PYTHON_JIT="0",
                           PYTHONPATH=os.pathsep.join(paths))
                cmd = [sys.executable, "-S", __file__, "--worker", engine, group, str(i)]
                records.append(json.loads(subprocess.check_output(cmd, env=env, text=True)))
        output.write_text(json.dumps(records, indent=1) + "\n")
    with output.with_suffix(".csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("workload", *(engine + "_ns" for engine in ENGINES)))
        for name in [fn.__name__ for fn, *_ in WORK] + ["richards"]:
            values = []
            for engine in ENGINES:
                process_medians = [
                    statistics.median(record["rows"][name]["samples_ns"])
                    for record in records
                    if record["engine"] == engine and name in record["rows"]
                ]
                values.append(statistics.median(process_medians))
            writer.writerow((name, *values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", type=Path, metavar="CSV",
                        help="profile Richards and measure individual bindings instead of timing")
    parser.add_argument("--worker", nargs=3, help=argparse.SUPPRESS)
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--output", type=Path, default=Path("measurements.json"))
    args = parser.parse_args()
    if args.worker:
        engine, group, index = args.worker
        print(json.dumps(worker(engine, group, int(index))))
    elif args.coverage:
        richards_coverage(args.coverage)
    elif args.rounds <= 0:
        parser.error("rounds must be positive")
    else:
        run(args.rounds, args.output)
