"""Validate and summarize matched fresh-process benchmark records."""
import argparse
import collections
import csv
import json
import math
from pathlib import Path
import statistics


def load(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def summarize(rows, reference='CPython 3.15', candidate='Psyco3 candidate 3.15'):
    expected = next(r['results']['data'] for r in rows if r['engine'] == reference and 'results' in r)
    outcomes = collections.defaultdict(list)
    rejected = []
    for row in rows:
        if 'results' not in row:
            rejected.append(dict(engine=row['engine'], round=row['round'], error=row.get('error')))
            continue
        for workload, result in row['results']['data'].items():
            if result['result'] != expected[workload]['result'] or not math.isfinite(statistics.median(result['samples_seconds'])):
                rejected.append(dict(engine=row['engine'], round=row['round'], workload=workload, result=result['result'], expected=expected[workload]['result']))
                continue
            outcomes[row['engine'], workload].append(statistics.median(result['samples_seconds']))
    medians = {key: statistics.median(value) for key,value in outcomes.items()}
    records=[]
    for (engine, workload), samples in sorted(outcomes.items()):
        candidate_time=medians.get((candidate,workload))
        baseline=medians.get((reference,workload))
        records.append(dict(engine=engine, workload=workload, processes=len(samples), median_ns=statistics.median(samples)*1e9,
                            min_process_median_ns=min(samples)*1e9, max_process_median_ns=max(samples)*1e9,
                            cpython_speedup=baseline/statistics.median(samples) if baseline else None,
                            time_vs_psyco_candidate=statistics.median(samples)/candidate_time if candidate_time else None))
    return records,rejected


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results')
    parser.add_argument('csv', nargs='?')
    parser.add_argument('--reference', default='CPython 3.15')
    parser.add_argument('--candidate', default='Psyco3 candidate 3.15')
    args=parser.parse_args()
    rows=load(args.results); records,rejected=summarize(rows, args.reference, args.candidate)
    by_engine=collections.defaultdict(list)
    for result in records: by_engine[result['engine']].append(result)
    for engine, values in sorted(by_engine.items()):
        times={r['workload']:r['median_ns'] for r in values}
        ratios=[r['time_vs_psyco_candidate'] for r in values if r['time_vs_psyco_candidate'] is not None]
        startup=[r['startup_seconds'] for r in rows if r['engine']==engine and r.get('startup_seconds') is not None]
        rss=[r['sampled_peak_rss_kib'] for r in rows if r['engine']==engine and 'sampled_peak_rss_kib' in r]
        richards=times.get('richards'); average=times.get('average-1000')
        print(f'{engine:32} {len(values):2} {richards/1e6 if richards else 0:9.3f} ms {average/1e3 if average else 0:9.3f} us  {math.exp(statistics.mean(map(math.log,ratios))) if ratios else 0:7.3f}x  {sum(r>1 for r in ratios):2}/{len(ratios):2}  start={statistics.median(startup)*1000 if startup else 0:.1f}ms  rss={statistics.median(rss)/1024 if rss else 0:.1f}MiB')
    print('runs',len(rows),'successful records',sum(r['processes'] for r in records),'rejected',len(rejected),rejected)
    if args.csv and records:
        with open(args.csv,'w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(records[0])); writer.writeheader(); writer.writerows(records)


if __name__=='__main__': main()
