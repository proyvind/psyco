"""Run with the target psyco installed. Linux, CPython 3.15 with JIT."""
import gc
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time


def kernel(a, b, c):
    return (a + b) * c


def worker(mode):
    assert sys._jit.is_enabled() == (mode == "jit")
    fn = kernel
    if mode in ("proxy", "bind"):
        import psyco
        if mode == "proxy":
            fn = psyco.proxy(kernel)
        else:
            psyco.bind(kernel)
    a, b, c = 2**53 + 1, -(2**53), 0.5
    gc.disable()
    for count in (20000, 200000):
        total = 0.0
        cpu = time.process_time_ns()
        start = time.perf_counter_ns()
        for _ in range(count):
            total += fn(a, b, c)
        elapsed = time.perf_counter_ns() - start
        used = time.process_time_ns() - cpu
        if total != count / 2:
            raise ValueError(total)
    print(json.dumps(dict(wall_ns=elapsed/count, cpu_ns=used/count,
                          rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))


def main():
    core = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {core})
    modes = ["plain", "jit", "proxy", "bind"]
    raw = {m: [] for m in modes}
    for i in range(12):
        for mode in modes[i%4:] + modes[:i%4]:
            env = dict(os.environ, PYTHON_JIT=str(int(mode == "jit")))
            out = subprocess.check_output([sys.executable, "-B", __file__, mode],
                                          env=env, timeout=10)
            raw[mode].append(json.loads(out))
    summary = {}
    for mode, samples in raw.items():
        times = [s["wall_ns"] for s in samples]
        median = statistics.median(times)
        summary[mode] = dict(median_ns=median, mad_ns=statistics.median(
            abs(t-median) for t in times), speedup=summary.get(
                "plain", {}).get("median_ns", median)/median)
    print(json.dumps(dict(platform=platform.platform(), python=sys.version,
                          core=core, raw=raw, summary=summary), indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        worker(sys.argv[1])
    else:
        main()
