"""Measure native coverage and elapsed time for byte loop variants."""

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
    ("mask_nonzero", "b & mask", "+=", "b"),
    ("mask_clear", "not b & mask", "+=", "b"),
    ("mask_equal", "(b & mask) == 3", "+=", "b"),
    ("mask_reverse", "3 < (b & mask)", "-=", "b"),
    ("mask_and_bound", "b & mask and b < hi", "+=", "b * scale"),
    ("two_masks", "(b & mask) != 3", "-=", "(b & 15) * scale"),
    ("count", "b >= lo", "+=", "1"),
    ("weighted_count", "lo <= b < hi", "+=", "scale"),
    ("subtract_literal", "b != lo", "-=", "3"),
    ("subtract_scale", "b <= hi", "-=", "scale"),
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


def measure(fn, operands, expected, repeat, backend):
    assert fn(*operands) == expected
    before = backend.native_stats()[1] if backend is not None else 0
    previous = before
    native_calls = 0
    samples = []
    for _ in range(repeat):
        start = time.perf_counter_ns()
        actual = fn(*operands)
        samples.append(time.perf_counter_ns() - start)
        assert type(actual) is int and actual == expected
        if backend is not None:
            completed = backend.native_stats()[1]
            native_calls += completed > previous
            previous = completed
    return samples, previous - before, native_calls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("python", "proxy", "full", "cinderx"), required=True)
    parser.add_argument("--size", type=int, default=131072)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--case", choices=[case[0] for case in CASES])
    args = parser.parse_args()
    if min(args.size, args.repeat) < 1:
        parser.error("size and repeat must be positive")
    values = dict(data=(bytes(range(256)) * ((args.size + 255) // 256))[:args.size],
                  lo=49, hi=207, mask=31, scale=3)
    backend = None
    if args.engine in ("proxy", "full"):
        import psyco
        backend = psyco._psyco
    elif args.engine == "cinderx":
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError("CinderX JIT is unavailable")
    for case in CASES:
        if args.case and case[0] != args.case:
            continue
        fn, params = make(case)
        operands = [values[p] for p in params]
        expected = fn(*operands)
        if args.engine == "cinderx":
            jit.force_compile(fn)
            if not jit.is_jit_compiled(fn):
                raise RuntimeError(f"CinderX could not compile {fn.__name__}")
        fast = psyco.proxy(fn) if args.engine == "proxy" else fn
        if args.engine == "full":
            psyco.full()
        try:
            samples, entered, native_calls = measure(fast, operands, expected, args.repeat, backend)
        finally:
            if args.engine == "full":
                psyco.stop()
        print(json.dumps(dict(case=case[0], native=entered if backend is not None else None,
                              native_calls=native_calls if backend is not None else None,
                              cinderx_compiled=args.engine == "cinderx", calls=args.repeat,
                              ns=statistics.median(samples), samples=samples, result=expected)))


if __name__ == "__main__":
    main()
