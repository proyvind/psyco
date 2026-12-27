"""Recalculate paired first-result times from bitwise_first.py or a raw archive."""

import argparse
import gzip
import json
from pathlib import Path
from statistics import median

BASE = "Integrated devel PGO"
TEST = "Tested PGO"
CASES = {"x&y": 0, "x|y": 11, "x^y": 11, "x<<y": 36, "x>>y": 2,
         "x+y": 11, "y>>x": 0}


def summarize(rows, controls=False):
    cases = {"x+y": 11, "x/y": 4.5} if controls else CASES
    count = 60 if controls else 24
    times = {}
    for row in rows:
        case, engine, trial = row["case"], row["engine"], row["round"]
        key = (case, engine, trial)
        if (key in times or case not in cases or engine not in (BASE, TEST)
                or trial not in range(1, count + 1) or row["rc"] or row["timed_out"]
                or float(row["result"]) != cases[case] or row["first_ns"] <= 0
                or row["first_ns"] != sum(row[k] for k in ("import_ns", "create_ns", "run_ns"))
                or (engine == TEST and row["dis"] != int(case == "y>>x"))):
            raise ValueError("bad or duplicate observation %r" % (key,))
        times[key] = row["first_ns"]
    if len(times) != len(cases) * count * 2:
        raise ValueError("incomplete paired observations")
    result = {}
    for case in sorted(cases):
        old = [times[case, BASE, i] for i in range(1, count + 1)]
        new = [times[case, TEST, i] for i in range(1, count + 1)]
        ratios = [x / y for x, y in zip(old, new)]
        center = median(ratios)
        result[case] = dict(base_ns=median(old), tested_ns=median(new),
                            paired=center, mad_ratio=median(abs(x - center) for x in ratios),
                            wins=sum(x > 1 for x in ratios), n=count)
    return result


def load(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt") as source:
            return json.load(source)["bitwise-first"]
    with path.open() as source:
        return [json.loads(line) for line in source]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    print(json.dumps(summarize(load(args.source), args.controls), indent=2))
