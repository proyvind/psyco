"""Summarize matched measurements, preserving all per-round samples."""
import csv
import json
import math
import statistics as stats
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
test = "Tested PGO"
base = "Integrated devel PGO"


def records(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def median(x):
    return stats.median(x)


def median_deviation(values):
    center = median(values)
    return median(abs(value - center) for value in values)


def save(name, header, rows):
    with (root / name).open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(header.split())
        writer.writerows(rows)


if (root / "cold-final.jsonl").exists():
    cold = defaultdict(dict)
    for record in records(root / "cold-final.jsonl"):
        case = record["protocol"], record["collection"]
        cold[case][record["round"], record["engine"]] = record
    rows = []
    for (proto, coll), data in sorted(cold.items()):
        pairs = [(data[i, "base"], data[i, "tested"]) for i in range(31)]
        for rec in data.values():
            rec["read_then_write_ns"] = sum(rec[k] for k in ("learn_wall_ns", "first_load_hit_ns", "first_dump_hit_ns"))
        for key in ("read_then_write_ns", "learn_wall_ns", "learn_cpu_ns", "first_load_hit_ns", "first_dump_hit_ns",
                    "process_wall_ns", "read_kib", "write_kib", "peak_rss_kib"):
            a, b = zip(*[(ref[key], new[key]) for ref, new in pairs])
            ratio = median(x / y for x, y in zip(a, b)) if min(b) > 0 else ""
            rows.append((proto, int(coll), key, len(pairs), median(a), median(b), ratio,
                         sum(y < x for x, y in zip(a, b)), median_deviation(a), median_deviation(b)))
    save("cold.csv", "protocol collection metric pairs baseline tested paired_speedup faster baseline_mad tested_mad", rows)

engines = [base, test, "PyPI 1.7.0a8", "Previous integrated 03efa05e",
           "CPython _pickle", "msgspec MessagePack"]
for label, source, labels in [
        ("hot", root, engines),
        ("hot-repeat", root / "hot-repeat", engines),
        ("aa", root / "aa", [base, test, "Identical control copy", "CPython _pickle", "msgspec MessagePack"]),
]:
    hot = defaultdict(list)
    for f in sorted(source.glob("*.jsonl") if label != "hot" else source.glob("hot-*.jsonl")):
        for row in records(f):
            hot[row["case"]].extend(row["samples"])
    rows = []
    for case, values in sorted(hot.items()):
        for timer, metric in enumerate(("cpu_ns", "wall_ns")):
            col = [[row[engine][timer] for row in values] for engine in range(len(labels))]
            for name, samples in zip(labels, col):
                tested = col[1]
                middle = median(samples)
                rows.append((case, name, metric, len(samples), middle,
                             median(abs(v - middle) for v in samples),
                             median(a / b for a, b in zip(samples, tested)),
                             sum(a > b for a, b in zip(samples, tested))))
    save(label + ".csv", "case comparator metric pairs median mad tested_speedup faster", rows)

measurements = defaultdict(dict)
errors = []
if (root / "suite").exists():
    for path in sorted((root / "suite").glob("*.jsonl")):
        for row in records(path):
            if row.get("rc") or "median_seconds" not in row:
                errors.append((path.name, row["workload"], row["engine"], row["round"],
                               row.get("error", ""), row.get("timed_out", False)))
            elif not path.name.startswith("retry-"):
                measurements[row["workload"]][row["engine"], row["round"]] = row["median_seconds"]
        if path.name.startswith("retry-"):
            batch = records(path)
            if len(batch) == 6 and all("median_seconds" in row and not row.get("rc") for row in batch):
                case = batch[0]["workload"]
                measurements[case] = {(row["engine"], row["round"]): row["median_seconds"] for row in batch}
rows = []
for case, data in sorted(measurements.items()):
    for engine in (base, "CPython 3.15"):
        trials = sorted(i for (name, i) in data if name == test and (engine, i) in data)
        if trials:
            a, b = zip(*[(data[engine, i], data[test, i]) for i in trials])
            rows.append((case, engine, len(trials), median(a), median(b),
                         median_deviation(a), median_deviation(b), median(x / y for x, y in zip(a, b))))
save("suite.csv", "case comparator paired_rounds comparator_s tested_s comparator_mad_s tested_mad_s speedup", rows)
save("suite-errors.csv", "ledger case engine round error timed_out", errors)
for engine in (base, "CPython 3.15"):
    ratios = [row[-1] for row in rows if row[1] == engine]
    if ratios:
        print(engine, len(ratios), stats.geometric_mean(ratios))

data = defaultdict(list)
missing = []
for filename, group in (("general.jsonl", "general"), ("thread.jsonl", "thread")):
    ledger = root / filename
    if not ledger.exists():
        continue
    for row in records(ledger):
        engine = row["engine"]
        if row.get("rc") or "results" not in row:
            missing.append((group, engine, row.get("round", ""), row.get("rc", ""),
                            row.get("error", row.get("stderr", ""))))
            continue
        category = "compiler" if engine in {"Numba", "Nuitka", "Cython"} else group
        for name, item in row["results"]["data"].items():
            data[category, name, "first_seconds", engine].append(item["first_seconds"])
            samples = item["samples_seconds"]
            data[category, name, "steady_seconds", engine].append(median(samples))
            data[category, name, "p95_seconds", engine].append(sorted(samples)[math.ceil(len(samples) * .95) - 1])
            warmup = item["warmup_seconds"]
            data[category, name, "warmup_seconds", engine].append(
                sum(warmup) * item["repeats"] if isinstance(warmup, list) else warmup)
            if category == "general" and engine == test:
                for key in ("first_seconds", "steady_seconds", "p95_seconds", "warmup_seconds"):
                    data["compiler", name, key, engine].append(data[category, name, key, engine][-1])
        for metric in ("wall_seconds", "startup_seconds", "sampled_peak_rss_kib",
                       "user_cpu_seconds", "system_cpu_seconds"):
            if row.get(metric) is not None:
                data[category, "process", metric, engine].append(row[metric])
rows = []
scopes = sorted({k[:3] for k in data})
for group, case, metric in scopes:
    ranked = sorted((median(values), engine, values)
                    for (g, c, m, engine), values in data.items() if (g, c, m) == (group, case, metric))
    candidate = data.get((group, case, metric, test), [])
    med = median(candidate) if candidate else None
    for rank, (middle, engine, values) in enumerate(ranked, 1):
        rows.append((group, case, metric, rank, engine, len(values), middle,
                     median(abs(v - middle) for v in values),
                     middle / med if med else ""))
save("matrix.csv", "group case metric rank engine repeats median mad candidate_speedup", rows)
save("matrix-errors.csv", "group engine round result detail", missing)
scored = defaultdict(list)
for group, case, metric, rank, engine, n, value, mad, ratio in rows:
    if ratio not in ("", 0) and case != "process":
        scored[group, metric, engine].append(ratio)
save("geomeans.csv", "group metric comparator count candidate_speedup",
     [(g, m, e, len(v), stats.geometric_mean(v)) for (g,m,e),v in sorted(scored.items())])

for label in ("guard", "guard-repeat", "guard-record"):
    if not (root / (label+".jsonl")).exists():
        continue
    grouped = defaultdict(list)
    for x in records(root / (label + ".jsonl")):
        grouped[x["case"], x["op"]].append(x["timings_ns"])
    rows = []
    for (case, op), series in sorted(grouped.items()):
        for timer, name in enumerate(("cpu_ns", "wall_ns")):
            for i, engine in ((0, base), (2, "CPython _pickle")):
                control, candidate = zip(*[(x[i][timer], x[1][timer]) for x in series])
                rows.append((case, op, engine, name, len(series), median(control),
                             median(candidate), median(a / b for a, b in zip(control, candidate)),
                             sum(a > b for a, b in zip(control, candidate))))
    save(label + ".csv", "case op comparator metric pairs base_median candidate_median speedup faster", rows)

if (root / "recheck.jsonl").exists():
    paired = defaultdict(dict)
    for row in records(root / "recheck.jsonl"):
        if row.get("rc") == 0 and "median_seconds" in row:
            paired[row["workload"], row["round"]][row["engine"]] = row["median_seconds"]
    rows = []
    for case in sorted({k for k, _ in paired}):
        for engine in (base, "CPython 3.15"):
            values = [(d[engine], d[test]) for (c, _), d in paired.items()
                      if c == case and d.keys() >= {engine, test}]
            if values:
                control, candidate = zip(*values)
                rows.append((case, engine, len(values), median(control), median(candidate),
                             median(a / b for a, b in values), sum(a > b for a, b in values)))
    save("recheck.csv", "case comparator pairs base_s candidate_s speedup faster", rows)
if (root / "poly.jsonl").exists():
    rows = []
    for x in records(root / "poly.jsonl"):
        if "n" not in x:
            continue
        for timer, metric in enumerate(("cpu_ns", "wall_ns")):
            for i, name in ((0, base), (2, "CPython _pickle")):
                controls, candidate = zip(*[(p[i][timer], p[1][timer]) for p in x["samples"]])
                rows.append((x["op"], x["n"], metric, name, len(controls), median(controls),
                             median(candidate), median(a/b for a,b in zip(controls, candidate))))
    save("poly.csv", "op shapes metric comparator pairs median_base median_tested speedup", rows)

if (root / "rich-controls.jsonl").exists():
    rich = defaultdict(list)
    for item in records(root / "rich-controls.jsonl"):
        rich[item["case"]].append(item["pair"])
    rows = []
    for case, run in sorted(rich.items()):
        for i, key in enumerate(("cpu_ns", "wall_ns")):
            controls, candidates = zip(*[(a[i], b[i]) for a,b in run])
            rows.append((case,key,len(controls),median(controls),median(candidates),
                         median(a/b for a,b in zip(controls,candidates)),
                         sum(a>b for a,b in zip(controls,candidates))))
    save("rich-controls.csv", "case metric pairs median_base median_tested speedup faster", rows)

if (root / "startup.jsonl").exists():
    results = defaultdict(list)
    failures = []
    initial = records(root / "startup.jsonl")
    extra = records(root/"startup-retry.jsonl") if (root/"startup-retry.jsonl").exists() else []
    from collections import Counter
    count = Counter((x["engine"], x["phase"]) for x in initial if x.get("rc") == 0 and not x.get("error"))
    kept = []
    for x in extra:
        k = x["engine"], x["phase"]
        if x.get("rc") or x.get("error"):
            failures.append((*k,x["round"],x.get("error")))
        elif count[k] < 5:
            kept.append(x)
            count[k] += 1
    for x in initial + kept:
        if x.get("rc") != 0 or x.get("error"):
            failures.append((x["engine"],x["phase"],x["round"],x.get("error")))
            continue
        for key in ("wall_seconds","internal_seconds"):
            if key in x:
                results[x["phase"],key,x["engine"]].append(x[key])
    rows = []
    for phase, metric, engine in sorted(results):
        samples = results[phase,metric,engine]
        middle = median(samples)
        rows.append((phase,metric,engine,len(samples),middle,median(abs(x-middle) for x in samples)))
    save("startup.csv", "phase metric engine n median mad", rows)
    save("startup-errors.csv", "engine phase round error", failures)

for filename in ("frame-bench", "frame-bench-repeat", "frame-origin-repeat", "frame-origin-aa"):
    ledger = root / (filename + ".jsonl")
    if not ledger.exists():
        continue
    cases = defaultdict(list)
    for row in records(ledger):
        cases[row["case"]].append(row)
    rows = []
    for case, values in sorted(cases.items()):
        for metric in ("wall_ns","cpu_ns","peak_rss_kib"):
            b,c = zip(*[(stats.mean(q[metric] for q in x["base"]),
                         stats.mean(q[metric] for q in x["tested"])) for x in values])
            rows.append((case,metric,len(values),median(b),median(c),
                         median(x/y for x,y in zip(b,c)),sum(y<x for x,y in zip(b,c)),
                         median_deviation(b),median_deviation(c)))
    save(filename+".csv", "case metric pairs median_base median_tested speedup faster base_mad tested_mad", rows)

if (root / "startup-pair.jsonl").exists():
    data = defaultdict(dict)
    for x in records(root / "startup-pair.jsonl"):
        if x.get("rc") == 0 and not x.get("error"):
            data[x["phase"],x["round"]][x["engine"]] = x
    rows = []
    for phase in sorted({k for k,_ in data}):
        for metric in ("wall_seconds", "internal_seconds"):
            values = [(d[base][metric],d[test][metric]) for (k,_),d in data.items()
                      if k == phase and all(e in d and metric in d[e] for e in (base,test))]
            if values:
                a, b = zip(*values)
                rows.append((phase,metric,len(values),median(a),median(b),
                             median(x/y for x,y in values),sum(x>y for x,y in values)))
    save("startup-pair.csv","phase metric pairs base_median tested_median speedup faster",rows)

if (root / "pickle-profile-control.jsonl").exists():
    by_case=defaultdict(list)
    for x in records(root / "pickle-profile-control.jsonl"):
        by_case[x["case"]].append(x["pair"])
    rows=[]
    for name,values in sorted(by_case.items()):
        for i,metric in enumerate(("cpu_ns","wall_ns")):
            a,b=zip(*[(stats.mean(x[i] for x in pair[0]),stats.mean(x[i] for x in pair[1])) for pair in values])
            rows.append((name,metric,len(values),median(a),median(b),
                         median(k/l for k,l in zip(a,b)),sum(k>l for k,l in zip(a,b))))
    save("pickle-profile-control.csv","case metric pairs median_base median_tested speedup faster",rows)
