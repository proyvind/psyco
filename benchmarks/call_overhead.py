"""Measure fresh scripts and warm method calls, with psyco.full() for every Psyco run."""

import sys


class Point:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x, self.y = x, y

    def coords(self):
        return self.x, self.y


def value(point):
    x, y = point.coords()
    return x + y


def scaled_tuple(values, i, stop, scale):
    total = 0
    while i < stop:
        total += values[i] * scale
        i += 1
    return total


def scaled_items(values, factor):
    total = 0
    for value in values:
        total += value * factor
    return total


def dot(a, b):
    return a.width * b.width + a.height * b.height


class Dimensions:
    def __init__(self, width, height):
        self.width = width
        self.height = height


    def area(self):
        return self.width * self.height


def scaled_area(rect, scale):
    return rect.area() * scale


def invoice(rows, scale):
    def price(row):
        return scaled_area(row, scale)
    return sum(map(price, rows))


def area(rect):
    return rect.width * rect.height


def affine(x):
    return x * 7 - 1


def worker(engine, task):
    if engine == "cinderx":
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError("CinderX JIT is unavailable")
        jit.auto()
    elif engine != "python":
        import psyco
        if engine == "scoped":
            psyco.profile(module=__name__)
        elif engine == "profile":
            psyco.profile()
        else:
            psyco.full()
    if task == "startup":
        return 0, []
    if task == "json":
        import json
        rows = json.loads('[{"active":true,"count":37},{"active":false,"count":65}]')
        return sum(row["count"] for row in rows if row["active"]), []
    if task == "invoice":
        return invoice([Dimensions(i, 17) for i in range(1000)], 3), []
    if task in ("method_int", "method_float"):
        import timeit
        args = (371, 175, 5) if task == "method_int" else (37.25, 1.75, 0.5)
        rect, scale = Dimensions(*args[:2]), args[2]
        timer = timeit.Timer("scaled_area(rect, scale)", globals={
            "scaled_area": scaled_area, "rect": rect, "scale": scale})
        return scaled_area(rect, scale), [s * 1e9 / 300000 for s in timer.repeat(5, 300000)]
    if task == "dot":
        import timeit
        a, b = Dimensions(3.5, 2.0), Dimensions(5.0, 1.0)
        timer = timeit.Timer("dot(a, b)", globals={"dot": dot, "a": a, "b": b})
        return dot(a, b), [s * 1e9 / 300000 for s in timer.repeat(5, 300000)]
    if task in ("scaled_items", "warm_scaled_items", "warm_scaled_floats"):
        values = tuple(range(256)) * 16
        scale = 0.5 if task == "warm_scaled_floats" else 7
        if task == "warm_scaled_floats":
            values = tuple(map(float, values))
        result = scaled_items(values, scale)
        if task == "scaled_items":
            return result, []
        import timeit
        timer = timeit.Timer("scaled_items(values, scale)", globals={
            "scaled_items": scaled_items, "values": values, "scale": scale})
        return result, [s * 1e9 / 256 for s in timer.repeat(5, 256)]
    if task == "fields":
        import timeit
        rect = Dimensions(37.25, 1.75)
        result = area(rect)
        timer = timeit.Timer("area(rect)", globals={"area": area, "rect": rect})
        return result, [s * 1e9 / 300000 for s in timer.repeat(5, 300000)]
    if task == "mixed":
        import itertools
        import timeit
        values = itertools.cycle((3, 2.5))
        timer = timeit.Timer(lambda: affine(next(values)))
        return affine(3) + affine(2.5), [s * 1e9 / 200000 for s in timer.repeat(5, 200000)]
    if task in ("tuple", "warm_tuple"):
        data = tuple(range(4096))
        result = scaled_tuple(data, 0, len(data), 7)
        if task == "tuple":
            return result, []
        import timeit
        timer = timeit.Timer(lambda: scaled_tuple(data, 0, len(data), 7))
        return result, [s * 1e9 / 256 for s in timer.repeat(5, 256)]
    point = Point(521, 317)
    if task == "points":
        return sum(value(point) for _ in range(1000)), []
    import timeit
    for _ in range(32):
        assert value(point) == 838
    timer = timeit.Timer("value(point)", globals={"value": value, "point": point})
    calls = 200000
    return value(point), [seconds * 1e9 / calls for seconds in timer.repeat(5, calls)]


def measure():
    import argparse
    import ast
    import json
    import os
    import statistics
    import subprocess
    import time

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--processes", type=int, default=7)
    parser.add_argument("--engine", nargs="+", default=["python", "psyco"])
    args = parser.parse_args()
    os.sched_setaffinity(0, {args.cpu})
    if args.processes < 1:
        parser.error("expected a positive process count")
    tuple_sum = 4095 * 4096 // 2 * 7
    for task, expected in (("startup", 0), ("json", 37), ("points", 838000), ("warm", 838),
                           ("tuple", tuple_sum), ("warm_tuple", tuple_sum), ("mixed", 36.5), ("fields", 65.1875),
                           ("invoice", 499500 * 17 * 3), ("method_int", 324625), ("method_float", 32.59375),
                           ("dot", 19.5), ("scaled_items", 3655680), ("warm_scaled_items", 3655680),
                           ("warm_scaled_floats", 261120.0)):
        for rep in range(args.processes):
            i = rep % len(args.engine)
            for engine in args.engine[i:] + args.engine[:i]:
                env = dict(os.environ, PYTHON_JIT="0", PYTHONHASHSEED="1")
                path = env.get("BENCH_" + engine.upper())
                if path:
                    env["PYTHONPATH"] = os.pathsep.join([path, env.get("PYTHONPATH", "")])
                start = time.perf_counter_ns()
                raw = subprocess.check_output([sys.executable, *(["-S"] if sys.flags.no_site else []), __file__, "--worker", engine, task], env=env)
                elapsed = time.perf_counter_ns() - start
                result, samples = ast.literal_eval(raw.decode())
                if result != expected:
                    raise AssertionError((engine, task, result))
                print(json.dumps(dict(workload=task, engine=engine, process=rep,
                                      median=statistics.median(samples) if samples else elapsed / 1e6,
                                      units="ns/call" if samples else "ms/process")), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(repr(worker(*sys.argv[2:])))
    else:
        measure()
