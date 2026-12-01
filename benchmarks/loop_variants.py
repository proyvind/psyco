"""Measure native coverage and elapsed time for ten byte loop variants."""

import argparse
import json
import re
import statistics
import time


CASES = (
    ("weighted_ge", "b >= lo", "+=", "b * scale"),
    ("weighted_gt", "b > lo", "+=", "b * scale"),
    ("below", "b < hi", "+=", "b"),
    ("inclusive_upper", "b <= hi", "+=", "b"),
    ("equal", "b == lo", "+=", "b"),
    ("exclude", "b != lo", "+=", "b"),
    ("two_bounds", "b >= lo and b < hi", "+=", "b * scale"),
    ("subtract", "b >= lo", "-=", "b * scale"),
    ("mask", "b > lo", "+=", "b & 15"),
    ("mask_weighted", "lo <= b and b <= hi", "-=", "(b & mask) * scale"),
)


def make(case):
    name, predicate, update, term = case
    used = set(re.findall(r"[a-z]+", predicate + " " + term))
    params = ["data", *(p for p in ("lo", "hi", "mask", "scale") if p in used)]
    source = (f"def {name}({', '.join(params)}):\n"
              "    total = 0\n    for b in data:\n"
              f"        if {predicate}:\n            total {update} {term}\n    return total")
    scope = {}
    exec(source, scope)
    return scope[name], params


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("python", "proxy", "cinderx"), required=True)
    parser.add_argument("--size", type=int, default=131072)
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if min(args.size, args.repeat) < 1:
        parser.error("size and repeat must be positive")
    values = dict(data=(bytes(range(256)) * ((args.size + 255) // 256))[:args.size],
                  lo=49, hi=207, mask=31, scale=3)
    if args.engine == "proxy":
        import psyco
    elif args.engine == "cinderx":
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError("CinderX JIT is unavailable")
    for case in CASES:
        fn, params = make(case)
        operands = [values[p] for p in params]
        expected = fn(*operands)
        if args.engine == "cinderx":
            jit.force_compile(fn)
            if not jit.is_jit_compiled(fn):
                raise RuntimeError(f"CinderX could not compile {fn.__name__}")
        fast = psyco.proxy(fn) if args.engine == "proxy" else fn
        assert fast(*operands) == expected
        before = psyco._psyco.native_stats()[1] if args.engine == "proxy" else 0
        samples = []
        for _ in range(args.repeat):
            start = time.perf_counter_ns()
            actual = fast(*operands)
            samples.append(time.perf_counter_ns() - start)
            assert type(actual) is int and actual == expected
        entered = psyco._psyco.native_stats()[1] - before if args.engine == "proxy" else 0
        print(json.dumps(dict(case=case[0], native=entered if args.engine == "proxy" else None,
                              cinderx_compiled=args.engine == "cinderx", calls=args.repeat,
                              ns=statistics.median(samples), samples=samples, result=actual)))


if __name__ == "__main__":
    main()
