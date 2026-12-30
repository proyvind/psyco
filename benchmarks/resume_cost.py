"""Run in fresh processes with PYTHONPATH selecting the installed build."""
import json
import sys
import time


def stream(n):
    for i in range(n):
        yield i


def leaf(i):
    return i + 1


def calls(n):
    total = 0
    for i in range(n):
        total += leaf(i)
    return total


class Counter:
    def step(self, i):
        return i + 1


def methods(n):
    counter = Counter()
    total = 0
    for i in range(n):
        total += counter.step(i)
    return total


if __name__ == "__main__":
    if sys.argv[1] == "profile":
        import psyco
        psyco.profile(module=globals())
    results = []
    operations = [(lambda n: sum(stream(n)), -1), (calls, 1)]
    if "--methods" in sys.argv:
        operations.append((methods, 1))
    for operation, sign in operations:
        for n in (1000, 50000):
            start = time.process_time_ns()
            result = operation(n)
            elapsed = time.process_time_ns() - start
            assert result == n * (n + sign) // 2
        results.append(elapsed / n)
    print(json.dumps(results))
