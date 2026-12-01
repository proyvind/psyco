"""Run with a row count and optional repeat count, e.g. data_loops.py 100000 7."""

import sys


def group_rows(rows, wanted):
    totals = {}
    for category, status, amount in rows:
        if status == wanted:
            totals[category] = totals.get(category, 0) + int(amount)
    return totals


def filter_bytes(data, minimum, scale):
    total = 0
    for b in data:
        if b >= minimum:
            total += b * scale
    return total


def worker(engine, workload, filename):
    import resource
    import time
    start = time.perf_counter_ns()
    if engine != "python":
        import psyco
    loaded = time.perf_counter_ns()
    if workload != "buffer":
        import csv
        from itertools import islice
    fn = filter_bytes if workload == "buffer" else group_rows
    before = time.perf_counter_ns()
    if engine == "proxy":
        fn = psyco.proxy(fn)
    elif engine == "full":
        psyco.full()
    elif engine == "profile":
        psyco.profile()
    elif engine == "scoped":
        psyco.profile(module=__name__)
    prepared = time.perf_counter_ns()
    stream = open(filename, "rb") if workload == "buffer" else open(filename, newline="", encoding="utf-8")
    with stream:
        if workload == "buffer":
            data = memoryview(stream.read())
            args = (data, 64, 3)
        else:
            reader = csv.reader(stream)
            args = (list(reader) if workload == "rows" else reader, "paid")
        first = time.perf_counter_ns()
        if workload == "batches":
            result = {}
            while batch := tuple(islice(reader, 4096)):
                for key, value in fn(batch, "paid").items():
                    result[key] = result.get(key, 0) + value
        else:
            result = fn(*args)
        done = time.perf_counter_ns()
        if engine in ("profile", "scoped", "full"):
            psyco.stop()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return result, loaded - start, prepared - before, done - first, rss // 1024 if sys.platform == "darwin" else rss


def compare(count, repeats, formatted=False):
    import ast
    import json
    import os
    import statistics
    import subprocess
    import tempfile
    import time

    if min(count, repeats) < 1:
        raise SystemExit("row and repeat counts must be positive")
    cases = [(engine, work) for work in ("rows", "batches", "buffer")
             for engine in ("python", "proxy", "profile", "scoped")]
    cases.extend((engine, "stream") for engine in ("python", "proxy", "full", "profile", "scoped"))
    expected = {}
    measurements = {case: [] for case in cases}
    with tempfile.TemporaryDirectory() as tmp:
        filename = os.path.join(tmp, "transactions.csv")
        with open(filename, "w", encoding="utf-8", newline="") as stream:
            for i in range(count):
                number = i % 2001 - 1000
                amount = f" {number:+_d} " if formatted else str(number)
                print(f'group{i % 101},{"skip" if i % 4 == 0 else "paid"},{amount}', file=stream)
        for rep in range(repeats):
            for engine, work in cases[rep % len(cases):] + cases[:rep % len(cases)]:
                cmd = [sys.executable, *sys.orig_argv[1:sys.orig_argv.index(sys.argv[0])],
                       __file__, "--worker", engine, work, filename]
                start = time.perf_counter_ns()
                raw = subprocess.check_output(cmd)
                elapsed = time.perf_counter_ns() - start
                result, load, bind, loop, rss = ast.literal_eval(raw.decode())
                key = "buffer" if work == "buffer" else "rows"
                if result != expected.setdefault(key, result):
                    raise AssertionError((engine, work, "incorrect result"))
                measurements[engine, work].append((load, bind, loop, elapsed, rss))
    for (engine, work), values in measurements.items():
        medians = [round(statistics.median(x) / 1e6, 3) for x in list(zip(*values))[:4]]
        print(json.dumps(dict(engine=engine, workload=work, rows=count, runs=repeats,
                              import_ms=medians[0], setup_ms=medians[1],
                              first_call_ms=medians[2], process_ms=medians[3],
                              peak_rss_kib=statistics.median(v[4] for v in values))))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        result = worker(*sys.argv[2:])
        print(repr(result))
    else:
        import argparse
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("count", type=int, nargs="?", default=100000)
        parser.add_argument("repeats", type=int, nargs="?", default=7)
        parser.add_argument("--formatted", action="store_true", help="use signed, padded decimal fields with digit separators")
        args = parser.parse_args()
        compare(args.count, args.repeats, args.formatted)
