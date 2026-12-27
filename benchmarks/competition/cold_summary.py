"""Summarize cold.py records; never silently count failed or absent phases."""
import argparse
import collections
import csv
import json
import math
import statistics


def summarize(rows):
    samples = collections.defaultdict(list)
    failures = collections.Counter()
    for row in rows:
        key = row['engine'], row['phase']
        elapsed = row.get('wall_seconds') if key[1] == 'startup' else row.get('internal_seconds')
        if (row.get('error') or row.get('rc') != 0 or elapsed is None
                or not math.isfinite(elapsed) or elapsed < 0):
            failures[key] += 1
        else:
            samples[key].append(elapsed * 1000)
    medians = {key: statistics.median(values) for key, values in samples.items()}
    def same_class(other, engine):
        return (other == "Numba") == (engine == "Numba")

    records = []
    for key in sorted(samples.keys() | failures.keys()):
        engine, phase = key
        values = samples[key]
        median = medians.get(key)
        # Only rank the explicitly comparable first-result workload. Import
        # initialization differs across accelerator products, while bare
        # startup may be identical binaries under different labels.
        rank = (1 + sum(v < median for k, v in medians.items() if k[1] == phase
                         and same_class(k[0], engine))
                if median is not None and phase.startswith('first') else None)
        records.append(dict(engine=engine, phase=phase, successful=len(values),
                            failed=failures[key], median_ms=median,
                            min_ms=min(values) if values else None,
                            max_ms=max(values) if values else None,
                            mad_ms=(statistics.median(abs(x-median) for x in values)
                                    if values else None),
                            first_result_rank_within_run=rank))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw')
    parser.add_argument('csv')
    args = parser.parse_args()
    with open(args.raw) as source:
        records = summarize(json.loads(line) for line in source if line.strip())
    if not records:
        parser.error('no input records')
    with open(args.csv, 'x', newline='') as target:
        writer = csv.DictWriter(target, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


if __name__ == '__main__':
    main()
