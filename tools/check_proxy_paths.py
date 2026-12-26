"""Reproducible differential checks for numeric proxies, run outside timed regions."""

import argparse
import multiprocessing
import random
import struct
from concurrent.futures import ProcessPoolExecutor

import psyco


def divide(x, y):
    return x / y


def affine(x, y):
    return ((x * 3 + 1) / 7 - 2) / 5


def product(x, y):
    return (x - y) * (x + y)


def scaled(x, y):
    return (x + 1) / (y - 1)


def halves(x, y):
    return x // 2 + y // 4


def average(x, y):
    i = x
    while i > 0:
        y += i
        i -= 1
    return y / x


def with_default(x, y=7):
    return x / y


def add(x, y):
    return x + y


def local_ratio(x, y):
    u = x * 3
    v = y / 7
    return (u + v - 1) / 2


def local_negate(x, y):
    u = -x
    k = 2
    return (u + y) / k


def local_mix(x, y):
    u = x + 0.5
    v = y * 3
    return u + v


def copied_locals(x, y):
    a = b = x * 3
    return (a + b - 1) / y


def mixed_copied_locals(x, y):
    a = b = x + 0.25
    return (a * b + 1) / y


def overwritten_local(x, y):
    a, a = x + 0.25, 2
    return (a + y) / 7 + 0.25


def discarded_result(x, y):
    a, a = 1 / x, y + 1
    return a / 7


FUNCTIONS = (divide, affine, product, scaled, halves, average, with_default, add,
             local_ratio, local_negate, local_mix, copied_locals, mixed_copied_locals, overwritten_local, discarded_result)
INTS = (0, 1, -1, 2, -2, 7, -7, 31, 32, 52, 53, 62, 63, 64, 1023, 1074, 1100)
FLOATS = (0.0, -0.0, 5e-324, -5e-324, 1.0, -1.0, float("inf"), -float("inf"),
          float.fromhex("0x1.fffffffffffffp+1023"))


def operand(rng):
    kind = rng.randrange(5)
    if kind == 0:
        return rng.choice(FLOATS)
    if kind == 1:
        return rng.choice(INTS)
    if kind == 2:
        return rng.uniform(-1e10, 1e10)
    return rng.choice((-1, 1)) * (2 ** rng.choice(INTS[7:]) + rng.randrange(-3, 4))


def evaluate(fn, x, y, style):
    try:
        if style == 0:
            value = fn(x)
        elif style == 1:
            value = fn(y=y, x=x)
        else:
            value = fn(x, y)
    except ArithmeticError as error:
        return type(error), error.args
    if type(value) is float:
        return float, struct.pack("!d", value)
    return type(value), value


def check(job):
    index, seed, count = job
    fn = FUNCTIONS[index]
    proxy = psyco.proxy(fn)
    rng = random.Random(seed)
    before = psyco._psyco.native_stats()[1]
    for i in range(count):
        x = rng.randrange(-4, 80) if fn is average else operand(rng)
        y = operand(rng)
        style = i % 3 if fn is with_default else 2
        expected = evaluate(fn, x, y, style)
        actual = evaluate(proxy, x, y, style)
        if actual != expected:
            raise AssertionError((fn.__name__, seed, i, x, y, style, expected, actual))
    return fn.__name__, psyco._psyco.native_stats()[1] - before


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--seeds", type=int, default=32)
    parser.add_argument("--cases", type=int, default=512)
    parser.add_argument("--start-method", choices=multiprocessing.get_all_start_methods(),
                        help="explicit multiprocessing context for restricted runners")
    args = parser.parse_args()
    if min(args.workers, args.seeds, args.cases) < 1:
        parser.error("positive counts required")
    jobs = [(index, seed, args.cases) for index in range(len(FUNCTIONS))
            for seed in range(args.seeds)]
    hits = dict.fromkeys((fn.__name__ for fn in FUNCTIONS), 0)
    context = multiprocessing.get_context(args.start_method)
    with ProcessPoolExecutor(max_workers=args.workers, mp_context=context) as pool:
        for name, entries in pool.map(check, jobs):
            hits[name] += entries
    print(len(jobs) * args.cases, "matched outcomes", hits)
