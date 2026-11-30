"""Measure one dispatch configuration per process. Times are nanoseconds per call."""

import argparse
import json
import os
import platform
import statistics
import timeit


def byte_sum(data):
    total = 0
    for item in data:
        total += item
    return total


def byte_bits(data):
    total = 0
    for item in data:
        total += item.bit_count()
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("psyco", "python", "cinderx"), default="psyco")
    parser.add_argument("--sizes", type=int, nargs="+", default=(32, 128, 512, 4096, 65535))
    parser.add_argument("--repeat", type=int, default=7)
    args = parser.parse_args()
    if args.repeat < 1 or min(args.sizes) < 1:
        parser.error("sizes and repeat must be positive")
    if args.engine == "psyco":
        import psyco
    elif args.engine == "cinderx":
        import cinderx.jit as jit
        jit.auto()
        assert jit.is_enabled()
    report = dict(engine=args.engine, python=platform.python_version(), machine=platform.machine(),
                  cap=os.environ.get("PSYCO_SIMD_MAX_BITS"), rows=[])
    for size in args.sizes:
        data = (bytes(range(256)) * ((size + 255) // 256))[:size]
        for operation, fn, values in (("byte_sum", byte_sum, data), ("byte_bit_count", byte_bits, data),
                                      ("small_int_tuple", byte_sum, tuple(data))):
            expected = fn(values)
            target = psyco.proxy(fn) if args.engine == "psyco" else fn
            timer = timeit.Timer("target(values)", globals={"target": target, "values": values})
            if args.engine == "cinderx":
                jit.jit_suppress(timer.inner)
                for _ in range(2048):
                    target(values[:1])
                jit.wait_for_background_compiles()
            for _ in range(12):
                assert target(values) == expected
            if args.engine == "cinderx":
                jit.wait_for_background_compiles()
                assert jit.is_jit_compiled(fn)
            isa = psyco.cpu_features(size)[operation] if args.engine == "psyco" else None
            calls = max(16, min(100000, 2**20 // size))
            before = psyco._psyco.native_stats()[1] if args.engine == "psyco" else None
            times = [s * 1e9 / calls for s in timer.repeat(args.repeat, calls)]
            if args.engine == "psyco":
                assert psyco._psyco.native_stats()[1] >= before + args.repeat * calls
            report["rows"].append(dict(operation=operation, size=size, kernel=isa, calls=calls,
                                       median_ns=statistics.median(times), samples_ns=times))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
