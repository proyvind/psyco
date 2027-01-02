"""Pin one CPU, then pass previous, baseline and candidate site directories."""
import json
import os
import resource
import subprocess
import sys
import time


def measure(fn, args):
    for _ in range(100):
        if fn(*args) != 3.5:
            raise ValueError(fn)
    t = time.process_time_ns()
    start = time.perf_counter_ns()
    acc = 0.0
    for _ in range(10000):
        acc += fn(*args)
    end = time.perf_counter_ns()
    cpu = time.process_time_ns() - t
    if acc != 35000.0:
        raise ValueError(acc)
    return [cpu, end - start]


def worker(mode):
    ns = {}
    exec("def add(x,y): return x+y\nclass Item:\n def read(self,x): return x+0.5", ns)
    add = ns['add']
    read = ns['Item']().read
    if mode != 'plain':
        import psyco
        proxy = psyco.proxy(add)
    else:
        proxy = add
    row = {'proxy': measure(proxy, (3, 0.5))}
    if mode != 'plain':
        psyco.full(module=ns)
    row['profile_method'] = measure(read, (3,))
    row['profile_mixed'] = measure(add, (3, 0.5))
    if mode != 'plain':
        from psyco import portable_api
        if add not in portable_api._bound:
            raise RuntimeError("mixed function was not bound")
        psyco.stop()
    row['rss_kib'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(row))


def main():
    modes = ['plain'] + sys.argv[1:]
    if len(modes) != 4 or len(set(modes)) != 4:
        raise SystemExit("expected three distinct portable Psyco site directories")
    rows = []
    for i in range(3 * len(modes)):
        row = {}
        j = i % len(modes)
        for mode in modes[j:] + modes[:j]:
            row[mode] = json.loads(subprocess.check_output(
                [sys.executable, '-BS', __file__, mode],
                env=dict(os.environ, PYTHONPATH=mode, PYTHONHASHSEED='0'), timeout=30))
        rows.append(row)
    print(json.dumps(dict(cpu=list(os.sched_getaffinity(0)), python=sys.version,
                          rows=rows, columns=['process_cpu_ns_10000', 'wall_ns_10000'],
                          warmup=100)))


if __name__ == '__main__':
    if len(sys.argv) == 2:
        worker(sys.argv[1])
    else:
        main()
