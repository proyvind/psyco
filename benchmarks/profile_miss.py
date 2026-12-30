"""Run with plain or profile in a fresh interpreter."""
import json
import sys
import time


def target(a, b):
    return str(a + b)


if __name__ == "__main__":
    if sys.argv[1] == "profile":
        import psyco
        psyco.profile(module=globals(), threshold=1)
    samples = []
    for n in (100, 20000):
        start = time.process_time_ns()
        for i in range(n):
            assert target(2, 0.5) == "2.5"
        samples.append((time.process_time_ns() - start) / n)
    print(json.dumps(samples))
