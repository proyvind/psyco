"""Run pinned with two installed package paths. Emit paired CPU ns per call."""
import json
import os
import subprocess
import sys
import time


def worker():
    import psyco
    from resume_cost import Counter

    psyco.profile(module=vars(sys.modules[Counter.__module__]))
    obj = Counter()
    samples = []
    for n in (10000, 100000, 100000, 100000):
        total = 0
        start = time.process_time_ns()
        for i in range(n):
            total += obj.step(i)
        samples.append((time.process_time_ns() - start) / n)
        if total != n * (n + 1) // 2:
            raise RuntimeError(total)
    print(json.dumps(samples))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    else:
        first, second = sys.argv[1:]
        rows = []
        for i in range(32):
            order = (first, second) if i % 2 == 0 else (second, first)
            rows.append({path: json.loads(subprocess.check_output(
                [sys.executable, "-BS", __file__, "--worker"],
                env=dict(os.environ, PYTHONPATH=path, PYTHONHASHSEED="0"),
                timeout=10)) for path in order})
        print(json.dumps(rows))
