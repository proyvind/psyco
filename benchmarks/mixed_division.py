"""Compare full Psyco proxy calls with CPython. Run in each build's environment."""

import statistics
import sys
import timeit

import psyco


def average(n, total):
    i = n
    while i > 0:
        total += i
        i -= 1
    return total / n


def scale(x):
    return ((x * 3 + 1) / 7 - 2) / 5


def ratio(x, y):
    return x / y


def measure(name, fn, args, calls):
    fast = psyco.proxy(fn)
    expected = fn(*args)
    for _ in range(20):
        assert fast(*args).hex() == expected.hex()
    timers = [timeit.Timer("f(*args)", globals={"f": f, "args": args}) for f in (fn, fast)]
    samples = [[], []]
    before = psyco._psyco.native_stats()[1]
    for trial in range(9):
        for i in (trial % 2, 1 - trial % 2):
            samples[i].append(timers[i].timeit(calls) * 1e9 / calls)
    entries = psyco._psyco.native_stats()[1] - before
    reference, proxy = map(statistics.median, samples)
    print(f"{name:16} {reference:10.1f} {proxy:10.1f} {reference / proxy:7.2f}x {entries:10}")


if __name__ == "__main__":
    print(sys.version.split()[0], psyco._psyco.PROCESSOR, "median of 9 trials")
    print("case              CPython ns   proxy ns  speedup    entries")
    measure("average-1000", average, (1000, 0), 3000)
    measure("float-literals", scale, (1.125,), 100000)
    measure("small-ratio", ratio, (9, 2), 100000)
    measure("wide-ratio", ratio, (2**1100, 2**1101), 100000)
