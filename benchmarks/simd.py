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


def xor_items(data):
    total = 0
    for item in data:
        total ^= item
    return total


def sum_squares(data):
    total = 0
    for b in data:
        total += b * b
    return total


def crc32(data):
    crc = 0xffffffff
    for byte in data:
        crc ^= byte
        bits = 8
        while bits:
            crc = (crc >> 1) ^ (0xedb88320 & -(crc & 1))
            bits -= 1
    return crc ^ 0xffffffff


def crc32c(data):
    crc = 0xffffffff
    for byte in data:
        crc ^= byte
        bits = 8
        while bits:
            crc = (crc >> 1) ^ (0x82f63b78 & -(crc & 1))
            bits -= 1
    return crc ^ 0xffffffff


def count_word(x):
    return x.bit_count()


def length_word(x):
    return x.bit_length()


def clear_low(x):
    return x & (x - 1)


def isolate_low(x):
    return x & -x


def left_shift(x, n):
    return x << n


def right_shift(x, n):
    return x >> n


def count_fields(x):
    return (x & 4095).bit_count() + x.bit_length()


def scalar_add(x):
    return x + 37


def scalar_depth_6(x):
    return x * (2 + (x - (3 * (11 - x))))


def scalar_depth_16(x):
    return 17 + x * (13 + x * (11 + x * (7 + x * (5 + x * (3 + x * (2 + x * (1 - x)))))))


def workloads(group, sizes):
    if group == "scalar":
        for fn in (scalar_add, scalar_depth_6, scalar_depth_16):
            yield fn.__name__, None, fn, (5,), (5,), 1, 250000
        return
    if group == "bitops":
        word = -((1 << 49) + 37)
        for name, kernel, fn, args in (
            ("int_bit_count", "int_bit_count", count_word, (23987,)),
            ("int_bit_count_wide", "int_bit_count", count_word, (word,)),
            ("int_bit_length", "int_bit_length", length_word, (word,)),
            ("clear_low", "low_bit_mask", clear_low, (23987,)),
            ("isolate_low", "low_bit_mask", isolate_low, (23987,)),
            ("left_shift", "variable_shift", left_shift, (23987, 7)),
            ("right_shift", "variable_shift", right_shift, (word, 11)),
            ("count_fields", None, count_fields, (word,)),
        ):
            yield name, kernel, fn, args, args, 1, 250000
    for size in sizes:
        data = (bytes(range(256)) * ((size + 255) // 256))[:size]
        calls = max(16, min(100000, 2**20 // size))
        if group == "crc":
            calls = max(256, min(250000, 2**24 // size))
            for fn in (crc32, crc32c):
                yield fn.__name__, fn.__name__, fn, (data,), (data[:1],), size, calls
        elif group == "squares":
            yield "byte_sum_squares", "byte_sum_squares", sum_squares, (data,), (data[:1],), size, calls
        elif group == "bitops":
            # Keep the slice misaligned and break cancellation of repeated blocks.
            view = memoryview(b"!" + data[:-1] + bytes([data[-1] ^ 0xa5]))[1:]
            yield "byte_xor", "byte_xor", xor_items, (view,), (view[:1],), size, calls
        else:
            for name, fn, values in (("byte_sum", byte_sum, data), ("byte_bit_count", byte_bits, data),
                                     ("small_int_tuple", byte_sum, tuple(data))):
                yield name, name, fn, (values,), (values[:1],), size, calls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("psyco", "previous", "python", "cinderx", "zlib"), default="psyco")
    parser.add_argument("--group", choices=("reductions", "bitops", "scalar", "squares", "crc"), default="reductions")
    parser.add_argument("--sizes", type=int, nargs="+", default=(32, 128, 512, 4096, 65535))
    parser.add_argument("--repeat", type=int, default=7)
    args = parser.parse_args()
    if args.repeat < 1 or min(args.sizes) < 1:
        parser.error("sizes and repeat must be positive")
    if args.engine in ("psyco", "previous"):
        import psyco
    elif args.engine == "zlib":
        if args.group != "crc":
            parser.error("zlib supports the crc benchmark group")
        import zlib
    elif args.engine == "cinderx":
        import cinderx.jit as jit
        jit.auto()
        assert jit.is_enabled()
    report = dict(engine=args.engine, python=platform.python_version(), machine=platform.machine(),
                  cap=os.environ.get("PSYCO_SIMD_MAX_BITS"),
                  disable_word_isa=os.environ.get("PSYCO_DISABLE_WORD_ISA"), rows=[])
    if args.group == "scalar" and args.engine == "psyco":
        info = psyco.cpu_features()
        report.update(scalar_int_registers=info["scalar_int_registers"], scalar_int_ndd=info["scalar_int_ndd"])
    for name, key, fn, operands, warm, size, calls in workloads(args.group, args.sizes):
        if args.engine == "zlib" and fn is not crc32:
            continue
        expected = fn(*operands)
        target = psyco.proxy(fn) if args.engine in ("psyco", "previous") else fn
        if args.engine == "zlib":
            target = zlib.crc32
        elif args.group == "crc" and args.engine != "psyco":
            calls = max(1, 2**13 // size)
        scope = {"target": target, "a": operands[0]}
        statement = "target(a)"
        if len(operands) == 2:
            scope["b"] = operands[1]
            statement = "target(a, b)"
        timer = timeit.Timer(statement, globals=scope)
        if args.engine == "cinderx":
            jit.jit_suppress(timer.inner)
            for _ in range(2048):
                target(*warm)
            jit.wait_for_background_compiles()
            assert jit.is_jit_compiled(fn)
        for _ in range(12):
            result = target(*operands)
            assert type(result) is type(expected) and result == expected
        native = args.engine == "psyco"
        before = psyco._psyco.native_stats()[1] if native else None
        times = [s * 1e9 / calls for s in timer.repeat(args.repeat, calls)]
        if native:
            assert psyco._psyco.native_stats()[1] >= before + args.repeat * calls
        isa = psyco.cpu_features(size)[key] if native and key else None
        report["rows"].append(dict(operation=name, size=size, kernel=isa, calls=calls,
                                   median_ns=statistics.median(times), samples_ns=times))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
