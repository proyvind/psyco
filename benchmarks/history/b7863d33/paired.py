"""Run with two installed Psyco directories as arguments, CPython 3.15."""
import json
import os
import subprocess
import sys
import time

def increment(x):
    return x + 1

def worker():
    import psyco
    psyco.bind(increment)
    for command in sys.stdin:
        x = int(command)
        values = [x] * 2048
        assert list(map(increment, values)) == [x + 1] * len(values)
        start = time.process_time_ns()
        for _ in range(64):
            result = list(map(increment, values))
        elapsed = time.process_time_ns() - start
        assert result == [x + 1] * len(values)
        print(elapsed / (64 * len(values)), flush=True)

def sample(p, x):
    print(x, file=p.stdin, flush=True)
    return float(p.stdout.readline())

def compare():
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    args = [sys.executable, '-BS', __file__, '--worker']
    def launch(path):
        return subprocess.Popen(args, text=True, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,
                                env=dict(os.environ, PYTHONPATH=path, PYTHON_JIT='0'))
    with launch(sys.argv[1]) as a, launch(sys.argv[2]) as b:
        try:
            for i in range(41):
                for x in (3, 2**42, 2**61, -2**63, 2**100):
                    order = (a,b,b,a) if i % 2 == 0 else (b,a,a,b)
                    row = [sample(p,x) for p in order]
                    print(json.dumps([i,x,row if i%2==0 else row[::-1]]),flush=True)
        finally:
            a.stdin.close()
            b.stdin.close()

if __name__ == '__main__':
    if sys.argv[1] == '--worker':
        worker()
    else:
        compare()
