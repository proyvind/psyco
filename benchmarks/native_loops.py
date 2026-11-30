"""Time warmed calls. Run each engine in a fresh process."""

import argparse
import platform
import statistics
import timeit


def countdown(n):
    while n:
        n -= 1
    return n


def checksum(n):
    value = 0
    while n:
        if n & 1:
            value ^= n
        else:
            value += 2
        n -= 1
    return value


def stride_two(n):
    while n:
        n -= 2
    return n


def chained_bounds(n):
    hits = 0
    while n:
        if 120 < n < 650:
            hits += 1
        n -= 1
    return hits


def arithmetic(n):
    return (n - 3) * (n + 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("python", "psyco"), default="psyco")
    parser.add_argument("--repeat", type=int, default=7)
    parser.add_argument("--scale", type=int, default=1)
    args = parser.parse_args()
    if min(args.repeat, args.scale) < 1:
        parser.error("repeat and scale must be positive")
    if args.engine == "psyco":
        import psyco

    print(platform.python_version(), platform.machine(), args.engine)
    print("workload       ns/call")
    for fn, arg, number in (
        (countdown, 1000, 500),
        (checksum, 1000, 500),
        (stride_two, 1000, 500),
        (chained_bounds, 1000, 500),
        (arithmetic, 17, 20000),
    ):
        expected = fn(arg)
        target = fn
        if args.engine == "psyco":
            target = psyco.proxy(fn)
            before = psyco._psyco.native_stats()[1]
        for _ in range(20):
            if target(arg) != expected:
                raise RuntimeError(f"{fn.__name__} returned the wrong result")
        if args.engine == "psyco" and psyco._psyco.native_stats()[1] == before:
            raise RuntimeError(f"{fn.__name__} did not run natively")
        calls = number * args.scale
        timer = timeit.Timer("target(arg)", globals={"target": target, "arg": arg})
        seconds = statistics.median(timer.repeat(args.repeat, calls))
        print(f"{fn.__name__:10s} {seconds * 1e9 / calls:11.1f}")


if __name__ == "__main__":
    main()
