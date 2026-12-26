"""Summarize raw common-worker or manifest-grid records without hiding failures."""
import argparse
import collections
import csv
import gzip
import json
import math
import statistics
from pathlib import Path


def read_rows(paths):
    for path in paths:
        opener = gzip.open if str(path).endswith(".gz") else open
        with opener(path, "rt") as source:
            yield from (json.loads(line) for line in source if line.strip())


def engine_class(name):
    return "specialized_compiler" if name in ("Numba", "Nuitka", "Cython") else "interpreter"


def summarize(rows, reference, candidate, previous, suite):
    expected = {}
    for row in rows:
        if row["engine"] != reference:
            continue
        if suite and "samples_seconds" in row:
            expected[row["workload"]] = row.get("actual_name")
        elif not suite:
            for name, sample in row.get("results", {}).get("data", {}).items():
                expected[name] = sample["result"]
    values = collections.defaultdict(list)
    first = collections.defaultdict(list)
    failures = collections.Counter()
    process = collections.defaultdict(list)
    for row in rows:
        engine = row["engine"]
        process[engine].append(row)
        if suite:
            data = {row["workload"]: dict(result=row.get("actual_name"),
                                            samples_seconds=row.get("samples_seconds"))}
        else:
            data = row.get("results", {}).get("data", {})
            # A failed common process has no per-workload record; it is
            # reported at process level rather than invented per workload.
        for name, sample in data.items():
            key = engine, name
            times = sample.get("samples_seconds")
            if (name not in expected or sample["result"] != expected[name] or not times
                    or any(not math.isfinite(t) or t <= 0 for t in times)):
                failures[key] += 1
                continue
            values[key].append(statistics.median(times))
            initial = sample.get("first_seconds")
            if initial is not None and math.isfinite(initial):
                first[key].append(initial)
    med = {key: statistics.median(v) for key, v in values.items()}
    records = []
    for engine, workload in sorted(values.keys() | failures.keys()):
        key = engine, workload
        v = values[key]
        m = med.get(key)
        klass = engine_class(engine)
        peers = [x for (e, w), x in med.items() if w == workload and engine_class(e) == klass]
        def ratio(other):
            other_m = med.get((other, workload))
            return other_m / m if other_m is not None and m else None
        records.append(dict(engine=engine, engine_class=klass, workload=workload,
                            successful=len(v), failed=failures[key],
                            median_ns=m * 1e9 if m is not None else None,
                            min_ns=min(v)*1e9 if v else None,
                            max_ns=max(v)*1e9 if v else None,
                            mad_ns=statistics.median(abs(x-m) for x in v)*1e9 if v else None,
                            first_median_ms=statistics.median(first[key])*1e3 if first[key] else None,
                            speedup_vs_reference=ratio(reference),
                            speedup_vs_candidate=ratio(candidate),
                            speedup_vs_previous=ratio(previous),
                            rank_within_class=1+sum(x < m for x in peers) if m else None,
                            correctness=("no_valid_result" if m is None else
                                         "manifest_worker_success" if suite else "matched_reference_result")))
    by_engine = {}
    engine_workloads = {e: {w for ee, w in med if ee == e} for e in process}
    general = [e for e in process if engine_class(e) == "interpreter"]
    common = set.intersection(*(engine_workloads[e] for e in general)) if general else set()
    def gm(ratios):
        return math.exp(statistics.mean(map(math.log, ratios))) if ratios else None
    for e, rows_for_engine in process.items():
        keys = engine_workloads[e] & engine_workloads.get(reference, set())
        common_keys = keys & common
        timing_ratios = [med[reference, w]/med[e, w] for w in keys]
        shared_ratios = [med[reference, w]/med[e, w] for w in common_keys]
        def median_field(field):
            samples = [r[field] for r in rows_for_engine if r.get(field) is not None]
            return statistics.median(samples) if samples else None
        by_engine[e] = dict(engine_class=engine_class(e), measured_workloads=len(keys),
                            shared_workloads=len(common_keys),
                            pairwise_geomean_speedup_vs_reference=gm(timing_ratios),
                            common_geomean_speedup_vs_reference=gm(shared_ratios),
                            failed_processes=sum("samples_seconds" not in r if suite else "results" not in r for r in rows_for_engine),
                            process_rss_kib_median=median_field("sampled_peak_rss_kib"),
                            process_startup_seconds_median=median_field("startup_seconds"),
                            process_user_cpu_seconds_median=median_field("user_cpu_seconds"),
                            process_system_cpu_seconds_median=median_field("system_cpu_seconds"))
    return records, dict(reference=reference, candidate=candidate, previous=previous,
                         all_interpreter_common_workloads=sorted(common), engines=by_engine)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", nargs="+")
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--reference", default="CPython 3.15")
    parser.add_argument("--candidate", default="Psyco3 candidate 3.15")
    parser.add_argument("--previous", default="Psyco3 previous 3.15")
    parser.add_argument("--suite", action="store_true")
    args = parser.parse_args()
    records, report = summarize(list(read_rows(args.raw)), args.reference, args.candidate,
                                args.previous, args.suite)
    if not records:
        parser.error("no valid benchmark records")
    with args.csv.open("x", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    with args.summary.open("x") as target:
        json.dump(report, target, indent=2)
        target.write("\n")


if __name__ == "__main__":
    main()
