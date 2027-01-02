"""Pass pyperformance site directory followed by prior and current Psyco3 site dirs.

Use PSYCO_RICHARDS_QUICK=1 for six rounds with one warm sample each.
For a source checkout set PSYCO_SUITE_REV to the upstream revision.
"""
import importlib.metadata as md
import json
import os
import platform
import resource
import runpy
import statistics
import subprocess
import sys
import time
from pathlib import Path


QUICK = os.environ.get("PSYCO_RICHARDS_QUICK") == "1"


def worker(name, mode):
    start = time.perf_counter_ns()
    if mode in ('baseline', 'candidate'):
        import psyco
    imported = time.perf_counter_ns()
    path = Path(sys.argv[3]) / 'benchmarks' / ('bm_' + name) / 'run_benchmark.py'
    run = runpy.run_path(str(path))['Richards']().run
    setup = time.perf_counter_ns()
    if mode in ('baseline', 'candidate'):
        psyco.full(module=run.__globals__)
    ready = time.perf_counter_ns()
    samples = []
    for _ in range(3 if QUICK else 5):
        cpu = time.process_time_ns()
        begin = time.perf_counter_ns()
        ok = run(1)
        elapsed = time.perf_counter_ns() - begin
        samples.append([elapsed, time.process_time_ns() - cpu])
        if ok is not True:
            raise ValueError(name)
        if len(samples) == 1:
            # The parent timestamps launch, including interpreter startup.
            first = time.perf_counter_ns()
    print(json.dumps(dict(import_ns=imported-start, samples=samples,
                          setup_ns=ready-setup, first_timestamp_ns=first,
                          rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                          jit=bool(getattr(sys, '_jit', None) and sys._jit.is_enabled()),
                          suite=os.environ.get('PSYCO_SUITE_REV') or md.version('pyperformance'),
                          psyco=md.version('psyco3') if 'psyco' in sys.modules else None)))


def main():
    core = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {core})
    modes = ['plain', 'baseline', 'candidate']
    output = dict(core=core, python=sys.version, platform=platform.platform(),
                  units='ns wall and CPU, first sample cold, discard second',
                  warm_samples=1 if QUICK else 3)
    for name in ('richards', 'richards_super'):
        rows = output[name] = []
        for i in range(6 if QUICK else 9):
            row = {}
            for m in modes[i%3:] + modes[:i%3]:
                paths = [sys.argv[1]]
                if m in modes[1:]:
                    paths.append(sys.argv[modes.index(m)+1])
                env = dict(os.environ, PYTHONPATH=os.pathsep.join(paths),
                           PYTHON_JIT=str(int(m == 'jit')), PYTHONHASHSEED='0')
                start = time.perf_counter_ns()
                data = json.loads(subprocess.check_output(
                    [sys.executable, '-BS', __file__, name, m, paths[0]], env=env, timeout=60))
                data['process_ns'] = time.perf_counter_ns() - start
                data['first_result_ns'] = data.pop('first_timestamp_ns') - start
                if not 0 < data['first_result_ns'] <= data['process_ns']:
                    raise RuntimeError("inconsistent process clocks")
                if data['jit'] != (m == 'jit'):
                    raise RuntimeError(m)
                data['warm_ns'] = statistics.median(x[0] for x in data['samples'][2:])
                data['warm_cpu_ns'] = statistics.median(x[1] for x in data['samples'][2:])
                row[m] = data
            rows.append(row)
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    if sys.argv[1] in ('richards', 'richards_super'):
        worker(*sys.argv[1:3])
    else:
        main()
