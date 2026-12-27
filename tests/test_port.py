"""Run directly on any supported Python 3 minor version, without pytest."""

import sys

gil_enabled = getattr(sys, "_is_gil_enabled", None)
started_without_gil = gil_enabled is not None and not gil_enabled()

import psyco

if started_without_gil:
    assert not gil_enabled(), "importing psyco enabled the GIL"


def verify(test):
    test()
    print("ok", test.__name__)



@verify
def test_lazy_public_api():
    has_frame_evaluator = hasattr(psyco._psyco, "_set_compiler")
    lazy_modules = {"psyco.portable_api", "psyco.frame", "psyco._frame_mode",
                    "psyco._loops"}
    assert lazy_modules.isdisjoint(sys.modules)
    assert set(psyco.__all__).issubset(dir(psyco))
    assert lazy_modules.isdisjoint(sys.modules)
    assert "__in_psyco__" in __import__("builtins").__dict__

    if has_frame_evaluator:
        from psyco import error, profile
        assert issubclass(error, Exception)
        assert callable(profile)
        assert "psyco._frame_mode" in sys.modules
        assert "psyco.frame" not in sys.modules

    namespace = {}
    exec("from psyco import *", namespace)
    if has_frame_evaluator:
        from psyco import frame as api
    else:
        from psyco import portable_api as api
    for name in ("proxy", "unproxy", "bind", "unbind", "profile", "full",
                 "stop", "cannotcompile", "error"):
        assert namespace[name] is getattr(api, name)
        assert getattr(psyco, name) is namespace[name]
    if started_without_gil:
        assert not gil_enabled()


@verify
def test_lazy_frontend():
    if hasattr(psyco._psyco, "_set_compiler"):
        dis_before = "dis" in sys.modules
        from psyco.fields import lower_frame

        def both(obj):
            return obj.ready and obj.enabled

        def either(obj):
            return obj.ready or obj.enabled

        def update(obj):
            obj.ready = True
            obj.enabled = False
            obj.marker = None
            return obj

        def reset(obj):
            obj.ready = False
            obj.ready = True

        plan = lower_frame(both.__code__)
        assert plan == ("read_fields", (("ready", 4), ("enabled", 0)), None)
        plan = lower_frame(either.__code__)
        assert plan == ("read_fields", (("ready", 2), ("enabled", 0)), None)
        class Flags:
            ready = False

        flags = Flags()
        token = object()
        flags.ready, flags.enabled = False, token
        fast = psyco.proxy(both)
        assert fast(flags) is False
        flags.ready = True
        assert fast(flags) is token
        del flags.enabled
        assert psyco.proxy(either)(flags) is True
        assert lower_frame(update.__code__) == (
            "write_fields", (("ready", True), ("enabled", False), ("marker", None)), True)
        assert lower_frame(reset.__code__) == (
            "write_fields", (("ready", False), ("ready", True)), False)
        assert psyco.proxy(update)(flags) is flags
        assert (flags.ready, flags.enabled, flags.marker) == (True, False, None)
        assert psyco.proxy(reset)(flags) is None and flags.ready is True

        def waiting(obj):
            return obj.ready or (not obj.enabled and obj.marker)

        def runnable(obj):
            return obj.ready and obj.enabled and not obj.marker

        assert lower_frame(waiting.__code__) == (
            "read_fields", (("ready", 2), ("enabled", 5), ("marker", 0)), None)
        assert lower_frame(runnable.__code__) == (
            "read_fields", (("ready", 4), ("enabled", 4), ("marker", 1)), None)
        wait, run = psyco.proxy(waiting), psyco.proxy(runnable)
        flags.ready, flags.enabled, flags.marker = token, False, token
        assert wait(flags) is token
        assert run(flags) is False
        flags.ready = False
        assert wait(flags) is token
        flags.ready, flags.enabled, flags.marker = True, True, False
        assert run(flags) is True
        del flags.enabled, flags.marker
        assert wait(flags) is True
        flags.ready = False
        assert run(flags) is False
        assert ("dis" in sys.modules) == dis_before
        assert "psyco.compiler" not in sys.modules

    from psyco.compiler import _crc_patterns, lower

    def divide(a, b):
        return a / b

    assert lower(divide.__code__) is not None
    assert _crc_patterns.cache_info().currsize == 0


def xor_loop(n):
    checksum = 0
    while n > 0:
        if n & 1:
            checksum ^= n
        else:
            checksum += 2
        n -= 1
    return checksum


@verify
def test_native_execution():
    f = psyco.proxy(xor_loop)
    before = psyco._psyco.native_stats()[1]
    assert f(1201) == xor_loop(1201)
    assert psyco._psyco.native_stats()[1] > before
    assert psyco.unproxy(f) is xor_loop


if getattr(sys.implementation, "_multiarch", "").startswith("mips"):

    @verify
    def test_mips_backend():
        family = "mips64" if sys.maxsize > 2**32 else "mips"
        suffix = "el" if sys.byteorder == "little" else ""
        assert psyco._psyco.PROCESSOR == family + suffix

        # 5,700 operations exceed a 16-bit byte offset even with o32 OpCalls.
        namespace = {}
        body = "    x = -x\n    x = ~x\n" * 950
        exec("def f(x):\n" + body + "    return x * 7\n", namespace)
        fast = psyco.proxy(namespace["f"])
        start = 0x102030405060708
        before = psyco._psyco.native_stats()[1]
        assert fast(start) == (start - 950) * 7
        assert psyco._psyco.native_stats()[1] > before


@verify
def test_wide_integers_across_jumps():
    def step(value, n):
        while n > 0:
            if n & 1:
                value += 0x100000001
            else:
                value -= 0x100000000
            n -= 1
        return value

    fast = psyco.proxy(step)
    before = psyco._psyco.native_stats()[1]
    for start in (1 << 40, -(1 << 40)):
        assert fast(start, 19) == step(start, 19)
    assert psyco._psyco.native_stats()[1] >= before + 2

    # Overflow in a helper must return through the same stack frame as success.
    start = (1 << 63) - 1
    assert fast(start, 1) == step(start, 1)
    assert fast(0, 2) == 1


@verify
def test_numeric_plans():
    from psyco.compiler import lower

    for fn, integer_op, float_op in (
        (lambda x, y: x - y, "sub", "fsub"),
        (lambda x: x + 1, "add", "fadd"),
        (lambda x: x + 1.0, "fadd", "fadd"),
        (lambda x, y: x / y, "fdiv", "fdiv"),
        (lambda x, y: x ^ y, "bitxor", None),
    ):
        plans = lower(fn.__code__)
        assert plans is not None
        for plan, op in zip(plans, (integer_op, float_op)):
            if op is None:
                assert plan is None
            else:
                assert (op, 0) in plan[0]

    for fn in (lambda x: (x + 1) + 0.5, lambda x: (x + 0.5) + 1, lambda x: x / 2):
        assert lower(fn.__code__)[0][2] == "mixed"


@verify
def test_mixed_numeric_expressions():
    import struct

    def quotient(i, j):
        return 1.0 / ((i + j) * (i + j + 1) // 2 + i + 1)

    def mixed(x, y):
        t = x // 8
        return (t - 0.5) * y / (2 + x)

    for fn in (quotient, mixed, lambda a, b: a / b):
        fast = psyco.proxy(fn)
        for x, y in ((7, 3), (-9, 4), (False, True), (2**53 + 1, 7),
                     (2**101, -3), (0.25, 1), (0, -2), (1, 0), (-1, 1), (-2, 9)):
            try:
                expected = fn(x, y)
            except ZeroDivisionError as expected_error:
                try:
                    fast(x, y)
                except ZeroDivisionError as actual:
                    assert actual.args == expected_error.args
                else:
                    raise AssertionError("missing ZeroDivisionError")
                continue
            before = psyco._psyco.native_stats()[1]
            assert struct.pack("d", fast(x, y)) == struct.pack("d", expected)
            if x == 7:
                assert psyco._psyco.native_stats()[1] > before


@verify
def test_constant_power_of_two_remainder():
    import math
    import struct
    from psyco.compiler import lower

    def remainder(x):
        return x % 8

    def scaled(x):
        return (x % 8 + 0.25) / 3

    def dynamic(x, divisor):
        return x % divisor

    assert lower(dynamic.__code__) is None
    plan = lower(remainder.__code__)
    mixed_plan = lower(scaled.__code__)
    assert plan is not None and ("bitand", 0) in plan[0][0]
    assert mixed_plan is not None and mixed_plan[0][2] == "mixed"

    class CustomInt(int):
        def __mod__(self, divisor):
            return 81

    cases = (-(1 << 63), (1 << 63) - 1, -9, -8, -1, 0, 1, 7, 8,
             1 << 100, -(1 << 101), False, True, -0.0, -9.5,
             math.inf, CustomInt(4))
    for fn in (remainder, scaled, lambda x: x % 1,
               lambda x: x % 4611686018427387904, lambda x: x % -8,
               lambda x: x % 7):
        fast = psyco.proxy(fn)
        for value in cases:
            expected = fn(value)
            actual = fast(value)
            assert type(actual) is type(expected)
            if type(expected) is float:
                assert struct.pack("d", actual) == struct.pack("d", expected)
            else:
                assert actual == expected
        if fn in (remainder, scaled):
            before = psyco._psyco.native_stats()[1]
            assert fast(-9) == fn(-9)
            assert psyco._psyco.native_stats()[1] > before

    def zero_division_args(fn):
        try:
            fn(1, 0)
        except ZeroDivisionError as exc:
            return exc.args
        raise AssertionError("missing ZeroDivisionError")

    assert zero_division_args(psyco.proxy(dynamic)) == zero_division_args(dynamic)


@verify
def test_negative_power_of_two_division():
    import math
    import struct
    from psyco.compiler import lower

    def quotient(x):
        return x // -8

    def remainder(x):
        return x % -8

    def mixed(x):
        return (x // -8 + x % -8 + 0.25) / 3

    def branched(x, count):
        while count > 0:
            x = (x // -8) if count & 1 else (x % -8)
            count -= 1
        return x

    for fn, op in ((quotient, "rshift"), (remainder, "bitand")):
        integer, floating = lower(fn.__code__)
        assert (op, 0) in integer[0] and floating is None
    assert lower(mixed.__code__)[0][2] == "mixed"
    assert lower(mixed.__code__, mixed_negative_divisor=False) is None
    for fn in (lambda x: x // -3, lambda x: x % -8.0, lambda x: (x + 0.25) % -8):
        assert lower(fn.__code__) is None

    class CustomInt(int):
        def __floordiv__(self, divisor):
            return 70 + divisor

        def __mod__(self, divisor):
            return 90 + divisor

    def outcome(fn, x):
        value = fn(x)
        return type(value), struct.pack("d", value) if type(value) is float else value

    values = (-(1 << 63), -(1 << 63) + 1, (1 << 63) - 1, -(1 << 90), 1 << 90,
              -9, -8, -7, -1, 0, 1, 7, 8, 9, False, True, -0.0, 0.0,
              9.5, -9.5, math.inf, -math.inf, math.nan, CustomInt(4))
    for fn in (quotient, remainder, mixed, lambda x: x // -1, lambda x: x % -1,
               lambda x: x // -9223372036854775808, lambda x: x % -9223372036854775808):
        fast = psyco.proxy(fn)
        for x in values:
            assert outcome(fast, x) == outcome(fn, x)
        before = psyco._psyco.native_stats()[1]
        assert fast(-9) == fn(-9)
        used_native = psyco._psyco.native_stats()[1] > before
        assert used_native == (fn is not mixed or hasattr(psyco._psyco, "_set_compiler"))

    fast = psyco.proxy(branched)
    before = psyco._psyco.native_stats()[1]
    assert fast(215, 7) == branched(215, 7)
    assert psyco._psyco.native_stats()[1] > before


@verify
def test_checked_integer_square():
    import math
    import struct
    from psyco.compiler import lower

    def integer_square(x):
        return x ** 2

    def ratio(x):
        return (x ** 2 + 0.25) / 3

    def float_base(x):
        return (x + 0.25) ** 2 / 3

    plans = lower(integer_square.__code__)
    assert plans is not None
    integer, floating = plans
    assert ("square", 0) in integer[0] and floating is None
    assert lower(float_base.__code__) is None
    assert lower((lambda x: x ** 2.0).__code__) is None
    assert lower((lambda x: x ** -2).__code__) is None

    class CustomInt(int):
        def __pow__(self, exponent):
            return 71 + exponent

    def outcome(fn, x):
        try:
            y = fn(x)
        except ArithmeticError as exc:
            return type(exc), exc.args
        return type(y), struct.pack("d", y) if type(y) is float else y

    for fn in (integer_square, ratio, float_base, lambda x: (x ** 2) / 17):
        fast = psyco.proxy(fn)
        for x in (False, True, -119, 0, 3037000499, -3037000499, 3037000500, -3037000500,
                  -(1 << 63), 1 << 90, -0.0, 1.25, 1e200, math.inf, math.nan,
                  1 + 2j, CustomInt(7)):
            assert outcome(fast, x) == outcome(fn, x)
        if fn in (integer_square, ratio):
            before = psyco._psyco.native_stats()[1]
            assert fast(-19) == fn(-19)
            assert psyco._psyco.native_stats()[1] > before

    def square_bytes(items):
        total = 0
        for item in items:
            total += item ** 2
        return total

    data = bytes(range(256)) * 19
    fast_bytes = psyco.proxy(square_bytes)
    before = psyco._psyco.native_stats()[1]
    assert fast_bytes(data) == square_bytes(data)
    assert psyco._psyco.native_stats()[1] > before


@verify
def test_integer_ratio_fallback():
    def divide(x, y):
        return x / y

    fast = psyco.proxy(divide)
    assert fast(9, 2) == 4.5
    # Converting operands separately can round twice or overflow.
    for x, y in (
        (2**53 + 1, 2**53 + 2),
        (-(2**63), -1),
        (2**1100, 2**1101),
        (-(2**1100), 2**1101),
        (2**63, -(2**63) - 1),
        (1, -(2**1075)),
        (-1, 2**1075),
        (0, -(2**1100)),
        (2**1100, 1),
        (2**1100, 0),
    ):
        try:
            expected = divide(x, y)
        except (OverflowError, ZeroDivisionError) as error:
            try:
                fast(x, y)
            except type(error) as actual:
                assert actual.args == error.args
            else:
                raise AssertionError((x, y, error))
        else:
            assert fast(x, y).hex() == expected.hex()
    assert fast(9, 2) == 4.5


@verify
def test_float_division_with_integer_constants():
    from psyco.compiler import lower

    for fn in (lambda x: x / 7, lambda x: 7 / x, lambda x: (x * 3 + 1) / 7,
               lambda x: x / 9007199254740992):
        fast = psyco.proxy(fn)
        for x in (1.25, -4.0, 0.0, -0.0, 5e-324, float("inf"), -float("inf")):
            try:
                expected = fn(x)
            except ZeroDivisionError as error:
                try:
                    fast(x)
                except ZeroDivisionError as actual:
                    assert actual.args == error.args
                else:
                    raise AssertionError("missing ZeroDivisionError")
            else:
                before = psyco._psyco.native_stats()[1]
                assert fast(x).hex() == expected.hex()
                assert psyco._psyco.native_stats()[1] > before
        # Installing a float variant must preserve the original integer plan.
        for n in (1, -(2**53 + 1), 2**63, -(2**100)):
            assert fast(n).hex() == fn(n).hex()

    # No early promotion of inexact literals or integer floor division.
    for fn in (lambda x: x / 9007199254740993, lambda x: (x // 8) / 3):
        assert lower(fn.__code__)[1] is None
        assert psyco.proxy(fn)(-9.5).hex() == fn(-9.5).hex()


@verify
def test_float_locals_with_integer_literals():
    from psyco.compiler import lower
    import math
    import struct

    def affine(x):
        y = x * 3
        return (y - 1) / 2

    def negate(x):
        y = -x
        divisor = 2
        return y / divisor

    def float_and_int_constants(x):
        y = x + 0.5
        return y * 3

    def overwrite(x):
        y = 2
        x = x * y
        y = x - 3
        return y / 7

    def chained(x):
        a = b = x * 3
        return (a + b - 1) / 7

    def copied_literal(x):
        a = b = 2
        return x * a + b

    def mixed_chained(x):
        a = b = x + 0.25
        return (a * b + 1) / 7

    def repeated_target(x):
        value, value = x + 0.25, 2
        return (value + x) / 7 + 0.25

    def discarded_division(x):
        value, value = 1 / x, x + 1
        return value / 7

    def outcome(fn, value):
        try:
            result = fn(value)
        except ArithmeticError as error:
            return type(error), error.args
        if type(result) is float:
            # NaN payloads are not specified by Python; signed zeros are.
            return float, "nan" if math.isnan(result) else struct.pack("!d", result)
        return type(result), result

    edge_values = (-0.0, 0.0, -1.125, 1.125, 5e-324, -5e-324,
                   float.fromhex("0x1.fffffffffffffp+1023"),
                   float("inf"), -float("inf"), float("nan"))
    for fn in (affine, negate, float_and_int_constants, overwrite,
               chained, copied_literal, mixed_chained, repeated_target):
        plan = lower(fn.__code__)
        assert plan and plan[1] is not None
        fast = psyco.proxy(fn)
        for x in edge_values:
            before = psyco._psyco.native_stats()[1]
            assert outcome(fast, x) == outcome(fn, x)
            assert psyco._psyco.native_stats()[1] > before
        for x in (False, True, 1, -(2**53+1), 2**63, -(2**100), 2**1100):
            assert outcome(fast, x) == outcome(fn, x)

    for fn in (mixed_chained, repeated_target):
        mixed_plan = lower(fn.__code__)
        assert mixed_plan[0][2] == "mixed"
        fast_mixed = psyco.proxy(fn)
        for x in (-9, 0, 9):
            before = psyco._psyco.native_stats()[1]
            assert outcome(fast_mixed, x) == outcome(fn, x)
            assert psyco._psyco.native_stats()[1] > before

    plan = lower(discarded_division.__code__)
    assert plan and plan[1] is not None
    fast = psyco.proxy(discarded_division)
    for x in edge_values:
        assert outcome(fast, x) == outcome(discarded_division, x)
    assert outcome(fast, 0.0)[0] is ZeroDivisionError
    before = psyco._psyco.native_stats()[1]
    assert outcome(fast, 2.0) == outcome(discarded_division, 2.0)
    assert psyco._psyco.native_stats()[1] > before

    def integer_tree(x):
        y = copy = 9007199254740992
        z = copy + 1
        return x - z + y

    def integer_zero(x):
        y, y = x + 0.25, 0
        z = -y
        return z * x

    def integer_return(x):
        y = x + 3
        return 2

    def unbound_local(x):
        if x:
            y = 2
        return y * x

    for fn in (integer_tree, integer_zero, integer_return, unbound_local):
        plan = lower(fn.__code__)
        assert plan is None or plan[1] is None
        fast = psyco.proxy(fn)
        for x in edge_values[2:]:
            assert outcome(fast, x) == outcome(fn, x)


@verify
def test_integer_loop_final_division():
    def average(n, total):
        i = n
        while i > 0:
            total += i
            i -= 1
        return total / n

    fast = psyco.proxy(average)
    for n, initial in ((1000, 0), (-2, 0), (3, 2**53), (2, 2**63 - 1), (1, -1)):
        before = psyco._psyco.native_stats()[1]
        assert fast(n, initial).hex() == average(n, initial).hex()
        if n == 1000:
            assert psyco._psyco.native_stats()[1] > before
    try:
        fast(0, 1)
    except ZeroDivisionError as error:
        assert error.args == ("division by zero",)
    else:
        raise AssertionError("missing ZeroDivisionError")
    assert fast(3, 0) == 2.0

    # Both branches join at the division, including its conversion guards.
    def choose(x, y):
        return x / (y if y else 1)

    select = psyco.proxy(choose)
    for x, y in ((9, 0), (0, -2), (2**53 + 1, 7)):
        assert select(x, y).hex() == choose(x, y).hex()

    # A different exit must not box an integer result as a float.
    def early(n):
        if n < 0:
            return n + 1
        return 1 / n

    result = psyco.proxy(early)(-3)
    assert type(result) is int and result == -2

    def repeated(n):
        while n > 1:
            n = n / 2
        return n / 3

    assert psyco.proxy(repeated)(7) == repeated(7)


@verify
def test_tuple_reductions():
    def add(values):
        total = 10001
        for item in values:
            total += item
        return total

    def subtract(unused, values):
        total = -3
        for item in values:
            total -= item
        return total

    def return_item(values):
        total = 0
        for item in values:
            total += item
        return item

    from psyco.compiler import lower

    assert lower(return_item.__code__) is None
    for fn, prefix in ((add, ()), (subtract, (None,))):
        fast = psyco.proxy(fn)
        for values in ((), (3,), (-1, 4), (1 << 43, -(1 << 43)), tuple(range(120))):
            before = psyco._psyco.native_stats()[1]
            result = fast(*prefix, values)
            assert psyco._psyco.native_stats()[1] > before
            assert result == fn(*prefix, values)
            if not values:
                assert result is fn(*prefix, values)

        for values in ([1, 4], (True, False), (1.25, 2), (0, 1 << 90), (1 << 62,) * 4):
            before = psyco._psyco.native_stats()[1]
            result = fast(*prefix, values)
            assert psyco._psyco.native_stats()[1] == before
            assert result == fn(*prefix, values)

    seen = []

    class Number(int):
        def __radd__(self, total):
            seen.append(total)
            return total + int(self)

    class Sequence(tuple):
        def __iter__(self):
            seen.append("iter")
            return iter((3,))

    fast = psyco.proxy(add)
    assert fast((2, Number(5))) == 10008 and seen == [10003]
    assert fast(Sequence((1, 2))) == 10004 and seen == [10003, "iter"]
    if not hasattr(psyco._psyco, "_set_compiler"):
        before = psyco._psyco.native_stats()[1]
        assert fast((1,) * 65536) == 75537
        assert psyco._psyco.native_stats()[1] == before


@verify
def test_cached_tuple_lanes():
    def add(data):
        n = 13
        for item in data:
            n += item
        return n

    def sub(data):
        n = -17
        for item in data:
            n -= item
        return n

    class Logged(int):
        def __radd__(self, other):
            seen.append(other)
            return other + int(self)

    seen = []
    for fn in (add, sub):
        fast = psyco.proxy(fn)
        for size in (7, 31, 32, 33, 511, 512, 513, 1031):
            values = tuple((-5, 0, 256, 1024)[i % 4] for i in range(size))
            assert fast(values) == fn(values)
            for index in (0, size // 2, size - 1):
                for item in (-6, 1025, 10**30, True, 3.5):
                    changed = values[:index] + (item,) + values[index + 1:]
                    assert fast(changed) == fn(changed)
    assert psyco.proxy(add)((1,) * 523 + (Logged(5),)) == 541 and seen == [536]


@verify
def test_byte_kernels():
    def add(data):
        total = -17
        for value in data:
            total += value
        return total

    def bits(data):
        total = 11
        for value in data:
            total += value.bit_count()
        return total

    def sub_bits(data):
        total = -3
        for value in data:
            total -= value.bit_count()
        return total

    def sub(data):
        total = 9223372036854775807
        for value in data:
            total -= value
        return total

    def overflow(data):
        total = 9223372036854775807
        for value in data:
            total += value
        return total

    def underflow(data):
        total = -9223372036854775808
        for value in data:
            total -= value.bit_count()
        return total

    data = bytes(range(256)) * 34
    for fn in (add, bits, sub_bits, sub):
        fast = psyco.proxy(fn)
        for size in (0, 1, 7, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129,
                     255, 256, 511, 512, 513, 1023, 4095, 4096, 4097, 8191):
            buf = data[1:1 + size]
            before = psyco._psyco.native_stats()[1]
            result = fast(buf)
            assert psyco._psyco.native_stats()[1] > before
            assert result == fn(buf)
            if not buf:
                assert result is fn(buf)
    for fn in (overflow, underflow):
        fast = psyco.proxy(fn)
        buf = bytes(4096) + bytes([255])
        assert fast(buf) == fn(buf)

    class Item:
        def bit_count(self):
            calls.append("bits")
            return 43

    class Subclass(bytes):
        def __iter__(self):
            calls.append("iter")
            return iter((Item(),))

    calls = []
    fast = psyco.proxy(bits)
    assert fast(Subclass(b"abc")) == 54 and calls == ["iter", "bits"]
    for obj in ((Item(),), [Item()]):
        assert fast(obj) == 54
    assert calls == ["iter", "bits", "bits", "bits"]
    for obj in (bytearray(data), memoryview(data)):
        assert fast(obj) == bits(obj)
    info = psyco.cpu_features(512)
    assert info["processor"] == psyco._psyco.PROCESSOR
    for op in ("byte_sum", "byte_bit_count", "byte_sum_squares"):
        assert info[op] == "baseline" or info[op] in info["features"]


@verify
def test_word_bit_operations():
    import operator

    def bit_count(x):
        return x.bit_count()

    def bit_length(x):
        return x.bit_length()

    def clear(x):
        return x & (x - 1)

    def isolate(x):
        return x & -x

    def fields(x):
        return ((x & 1023).bit_count() + 1) * x.bit_length()

    for fn in (bit_count, bit_length, clear, isolate, fields):
        fast = psyco.proxy(fn)
        for n in (0, 1, -1, 23, -57, True, False, 2**31 + 4, -(2**63), 2**63 - 1, 2**63, -(1 << 253)):
            before = psyco._psyco.native_stats()[1]
            actual = fast(n)
            if n == 23:
                assert psyco._psyco.native_stats()[1] > before
            expected = fn(n)
            assert type(actual) is type(expected) and actual == expected

    for fn, op in ((lambda a, n: a << n, operator.lshift), (lambda a, n: a >> n, operator.rshift)):
        fast = psyco.proxy(fn)
        for n in (0, 1, 7, 31, 32, 63, 64, 199, -1, True):
            for value in (0, 1, -1, True, 153, -123456, 2**63 - 1, -(2**63), 2**81):
                try:
                    expected = op(value, n)
                except ValueError:
                    try:
                        fast(value, n)
                    except ValueError as exc:
                        assert "negative shift count" in str(exc)
                    else:
                        raise AssertionError("negative shift succeeded")
                else:
                    actual = fast(value, n)
                    assert type(actual) is int and actual == expected

    calls = []

    class Override(int):
        def bit_count(self):
            calls.append(self)
            return "overridden"

    assert psyco.proxy(bit_count)(Override(5)) == "overridden" and calls == [5]

    def attr_only(x):
        return x.bit_count

    assert psyco.proxy(attr_only)(19)() == 3


@verify
def test_memoryview_reductions():
    from array import array

    def xor(data):
        total = -513
        for b in data:
            total ^= b
        return total

    def add(data):
        total = 47
        for b in data:
            total += b
        return total

    def pop(data):
        n = 13
        for b in data:
            n -= b.bit_count()
        return n

    buf = bytes((i * 19 + i // 13) & 255 for i in range(9000))
    def squares(data):
        total = 19
        for b in data:
            total += b * b
        return total

    for fn in (xor, add, pop, squares):
        fast = psyco.proxy(fn)
        for offset in (0, 1, 11):
            for n in (0, 1, 7, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 511, 512,
                      513, 4095, 4096, 4097, 8137):
                view = memoryview(buf)[offset:offset + n]
                before = psyco._psyco.native_stats()[1]
                actual = fast(view)
                assert psyco._psyco.native_stats()[1] > before
                assert actual == fn(view)
                if not len(view):
                    assert actual is fn(view)
                view.release()
        assert fast(buf) == fn(buf)
        mutable = bytearray(buf[:100])
        view = memoryview(mutable)
        import sysconfig
        readonly = view.toreadonly()
        before = psyco._psyco.native_stats()[1]
        actual = fast(readonly)
        ran_natively = psyco._psyco.native_stats()[1] > before
        assert ran_natively == (not sysconfig.get_config_var("Py_GIL_DISABLED"))
        assert actual == fn(readonly)
        for data in (view, readonly, memoryview(buf)[::-1], view[::3], view.cast("b"),
                     memoryview(array("H", [0, 256, 1023])), memoryview(buf).cast("@B")):
            assert fast(data) == fn(data)
        mutable[0] = 77
        assert fast(view) == fn(view)
        view.release()
        for invalid in (view, memoryview(buf[:8]).cast("B", (2, 4)), memoryview(buf[:1]).cast("B", ())):
            try:
                fn(invalid)
            except (ValueError, NotImplementedError, TypeError) as expected:
                try:
                    fast(invalid)
                except type(expected) as actual:
                    assert str(expected) == str(actual)
                else:
                    raise AssertionError("invalid view accepted")


@verify
def test_byte_square_overflow_and_dispatch():
    def subtract_from_zero(data):
        total = 0
        for b in data:
            total -= b * b
        return total

    # The result exceeds a dword even though every 4096-byte chunk fits.
    high = b"\xff" * 70000
    fast = psyco.proxy(subtract_from_zero)
    before = psyco._psyco.native_stats()[1]
    assert fast(high) == -70000 * 255**2
    assert psyco._psyco.native_stats()[1] > before

    def subtract(data):
        total = -9223372036854775808
        for b in data:
            total -= b * b
        return total

    def add(data):
        total = 9223372036854775807
        for b in data:
            total += b * b
        return total

    data = bytes(4096) + b"\xff" * 4097
    for fn, start, sign in ((subtract, -(1 << 63), -1), (add, (1 << 63) - 1, 1)):
        fast = psyco.proxy(fn)
        assert fast(data) == start + sign * 4097 * 255**2
        assert fast(b"") is fn(b"")

    calls = []
    class Item:
        def __mul__(self, other):
            assert other is self
            calls.append("mul")
            return 17
    class CustomBytes(bytes):
        def __iter__(self):
            calls.append("iter")
            yield Item()

    assert psyco.proxy(subtract)(CustomBytes(b"abc")) == -(1 << 63) - 17
    assert calls == ["iter", "mul"]


@verify
def test_crc_reductions():
    def make_crc(poly, rounds=8, final=0xffffffff):
        body = f"""
def crc(data):
    state = 0xffffffff
    for b in data:
        state ^= b
        remaining = {rounds}
        while remaining:
            state = (state >> 1) ^ ({poly} & -(state & 1))
            remaining -= 1
    return state ^ {final}
"""
        scope = {}
        exec(body, scope)
        return scope["crc"]

    raw = bytes((i * 33 + (i >> 4)) & 255 for i in range(8260))
    for poly, check in ((0xedb88320, 0xcbf43926), (0x82f63b78, 0xe3069283)):
        fn = make_crc(poly)
        fast = psyco.proxy(fn)
        assert fast(b"123456789") == check and fast(b"") == 0
        for n in (1, 15, 63, 64, 127, 128, 129, 191, 192, 255, 511, 513, 4095, 4096, 4097, 8193):
            data = memoryview(raw)[3:3+n]
            before = psyco._psyco.native_stats()[1]
            assert fast(data) == fn(data)
            assert psyco._psyco.native_stats()[1] > before
        for view in (memoryview(raw)[::3], memoryview(raw).cast("b")):
            assert fast(view) == fn(view)

        class CustomBytes(bytes):
            def __iter__(self):
                return iter(b"123456789")
        assert fast(CustomBytes(b"x")) == check
    from psyco.compiler import _crc_patterns, lower
    assert _crc_patterns.cache_info().currsize == 1
    assert _crc_patterns.cache_info().misses == 1
    for fn in (make_crc(0x04c11db7), make_crc(0xedb88320, 7), make_crc(0x82f63b78, final=0)):
        assert lower(fn.__code__) is None
        assert psyco.proxy(fn)(raw[:53]) == fn(raw[:53])


@verify
def test_float_variant_with_integer_literals():
    from psyco.compiler import lower
    import math

    def affine(x):
        return x * 7 - 1
    fast = psyco.proxy(affine)
    fast(1)
    for value in (13.25, 123, -0.0, -11, math.inf, 3.5):
        before = psyco._psyco.native_stats()[1]
        result = fast(value)
        assert type(result) is type(affine(value)) and result == affine(value)
        assert psyco._psyco.native_stats()[1] > before
    assert math.isnan(fast(math.nan)) and fast(10**100) == affine(10**100)

    class Number(float):
        def __mul__(self, other):
            return 50
    assert fast(Number(2)) == 49

    def literal(x):
        return 1
    def boolean(x):
        return x + True
    def large(x):
        return (2**53 + 1) - x
    for fn in (literal, boolean, large):
        plans = lower(fn.__code__)
        assert plans is None or plans[1] is None


@verify
def test_scaled_tuple_interval():
    def scaled(values, i, stop, scale):
        total = 0
        while i < stop:
            total += values[i] * scale
            i += 1
        return total

    fast = psyco.proxy(scaled)
    data = tuple(range(-150, 150))
    fast(data, 0, 100, 7)
    for start, stop in ((0, 300), (-300, 0), (-99, -3), (-50, 80), (500, 400)):
        before = psyco._psyco.native_stats()[1]
        assert fast(data, start, stop, -7) == scaled(data, start, stop, -7)
        assert psyco._psyco.native_stats()[1] > before

    # Python can grow the product or any intermediate sum independently.
    for values, scale in (((1 << 60,) * 16, 1), ((1 << 50, -(1 << 50)), 1 << 50),
                          ((3, 1 << 100), 2), ((1, 3.25), 3), ([1, 2], 3)):
        assert fast(values, 0, len(values), scale) == scaled(values, 0, len(values), scale)
    assert fast(data, 10**100, 0, None) == 0
    for start, stop in ((-301, 0), (299, 301)):
        try:
            fast(data, start, stop, 1)
        except IndexError:
            pass
        else:
            raise AssertionError("invalid tuple interval")

    seen = []
    class Item(int):
        def __mul__(self, rhs):
            seen.append(rhs)
            return 17
    assert fast((2, Item(3), 4), 0, 3, 5) == 47 and seen == [5]

    # Constant type is observable even on the empty path.
    from psyco._loops import loop_plan
    code = scaled.__code__
    assert loop_plan(code) == "scaled_tuple"
    assert loop_plan(code.replace(co_consts=tuple(0.0 if type(x) is int and x == 0 else x
                                                  for x in code.co_consts))) is None


@verify
def test_invariant_tuple_scale():
    import math
    import struct

    def scaled(values, i, stop, scale):
        total = 0
        while i < stop:
            total += values[i] * scale
            i += 1
        return total

    def each(scale, values):
        total = 0
        for value in values:
            total += value * scale
        return total

    def masked(values, scale):
        total = 0
        for value in values:
            total += (value & 255) * scale
        return total

    from psyco._loops import _scaled_items, loop_plan
    from psyco.compiler import lower
    assert loop_plan(_scaled_items.__code__) == lower(_scaled_items.__code__)

    fast, iterate = psyco.proxy(scaled), psyco.proxy(each)
    for values in ((1.5, -0.0, 2.5, 7, 2**65), (1e300, -1e300, 1e-300), tuple(range(100)) * 8):
        for factor in (0.0, -1.5, float("inf")):
            for lo, hi in ((0, len(values)), (-len(values), 2), (1, 1)):
                expected = scaled(values, lo, hi, factor)
                before = psyco._psyco.native_stats()[1]
                got = fast(values, lo, hi, factor)
                assert type(got) is type(expected)
                assert struct.pack("d", got) == struct.pack("d", expected)
                if not math.isnan(expected):
                    assert psyco._psyco.native_stats()[1] > before
            expected = each(factor, values)
            before = psyco._psyco.native_stats()[1]
            got = iterate(factor, values)
            assert struct.pack("d", got) == struct.pack("d", expected)
            if not math.isnan(expected):
                assert psyco._psyco.native_stats()[1] > before

    positive_nan = struct.unpack(">d", bytes.fromhex("7ff8000000000003"))[0]
    negative_nan = struct.unpack(">d", bytes.fromhex("fff8000000000005"))[0]
    values = (negative_nan, positive_nan)
    assert struct.pack("d", iterate(1.0, values)) == struct.pack("d", each(1.0, values))
    assert iterate(object(), ()) == 0
    assert iterate(3, (1000, 500)) == 4500
    assert iterate(3, bytes((3, 255))) == 774
    assert psyco.proxy(masked)((1000, 500), 3) == ((1000 & 255) + (500 & 255)) * 3
    assert iterate(1 << 55, (1 << 55, -(1 << 55))) == 0
    assert iterate(0, (1 << 180,)) == 0
    events = []
    class Element:
        def __mul__(self, scale):
            events.append(scale)
            return 3.5
    assert iterate(2.0, (1.0, Element())) == 5.5 and events == [2.0]
    try:
        iterate(2.5, (1, 1 << 2000))
    except OverflowError:
        pass
    else:
        raise AssertionError("integer too large to convert to float")


@verify
def test_grouped_rows():
    import sysconfig
    import types

    def group(rows, wanted):
        totals = {}
        for category, status, amount in rows:
            if status == wanted:
                totals[category] = totals.get(category, 0) + int(amount)
        return totals

    rows = [[str(i % 91), "skip" if i % 6 == 0 else "yes", str(300 - i)] for i in range(900)]
    rows.extend([["extra", "yes", "+12"], ["extra", "yes", "-15"], [None, "skip", object()]])
    fast = psyco.proxy(group)
    for data in (rows, tuple(map(tuple, rows)), []):
        before = psyco._psyco.native_stats()[1]
        assert list(fast(data, "yes").items()) == list(group(data, "yes").items())
        assert (psyco._psyco.native_stats()[1] > before) == (not sysconfig.get_config_var("Py_GIL_DISABLED"))

    seen = []
    def source():
        for row in rows:
            seen.append(row)
            yield row
    assert fast(source(), "yes") == group(rows, "yes") and seen == rows

    for amount in ("  +12 ", "1_000", "１２", str(1 << 100)):
        assert fast([["x", "yes", amount]], "yes") == {"x": int(amount)}
    assert fast([["x", "yes", "999999999999999999"]] * 11, "yes") == {"x": 11 * 999999999999999999}
    visited = []
    class Conversion:
        def __int__(self):
            visited.append(1)
            return 13
    assert fast(rows + [["late", "yes", Conversion()]], "yes")["late"] == 13 and visited == [1]
    for bad in (["x", "yes", "bad"], ["x", "yes"], ["a", "b", "c", "d"]):
        errors = []
        for fn in (group, fast):
            try:
                fn(rows + [bad], "yes")
            except ValueError as exc:
                errors.append(str(exc))
        assert len(errors) == 2 and errors[0] == errors[1]
    class Reordered(list):
        def __iter__(self):
            return iter(("changed", "yes", "12"))
    assert fast([Reordered(["orig", "yes", "2"])], "yes") == {"changed": 12}
    scope = {"__builtins__": {"int": int}}
    rebound = psyco.proxy(types.FunctionType(group.__code__, scope))
    sample = [("key", "yes", "5")]
    assert rebound(sample, "yes") == {"key": 5}
    scope["int"] = lambda _: 7
    assert rebound(sample, "yes") == {"key": 7}
    del scope["int"]
    scope["__builtins__"]["int"] = lambda _: 9
    assert rebound(sample, "yes") == {"key": 9}


@verify
def test_composed_byte_reductions():
    def masked(data, low, high, mask, scale):
        total = 0
        for b in data:
            if low <= b and b < high:
                total -= (b & mask) * scale
        return total

    def excluding(data, a, b):
        total = 0
        for x in data:
            if x != a and x != b:
                total += x
        return total

    def chained(data, a, b):
        total = 0
        for value in data:
            if b > value >= a:
                total += value
        return total

    def with_else(data, high):
        n = 0
        for x in data:
            if x < high:
                n += x
            else:
                n += 1
        return n

    from psyco.compiler import lower
    assert lower(masked.__code__)[0] == lower(excluding.__code__)[0] == "byte_loop"
    assert lower(with_else.__code__) is None
    data = bytes(range(256)) * 17
    f, g, chain = map(psyco.proxy, (masked, excluding, chained))
    for buf in (data, memoryview(data)[1:-2], b""):
        for lo, hi in ((-2**63, 2**63-1), (-20, -1), (0, 256), (31, 98), (127, 126), (256, 444)):
            for mask, scale in ((-1, 3), (0, 0), (31, -7)):
                before = psyco._psyco.native_stats()[1]
                assert f(buf, lo, hi, mask, scale) == masked(buf, lo, hi, mask, scale)
                assert g(buf, lo, hi) == excluding(buf, lo, hi)
                assert chain(buf, lo, hi) == chained(buf, lo, hi)
                assert psyco._psyco.native_stats()[1] >= before + 3
    if hasattr(psyco._psyco, "_set_compiler"):
        import types
        uncached = types.FunctionType(chained.__code__.replace(), globals())
        expected = chained(data, 0, 240)
        psyco.profile(threshold=100000)
        try:
            before = psyco._psyco.native_stats()[1]
            assert uncached(data, 0, 240) == expected
            assert psyco._psyco.native_stats()[1] == before + 1
        finally:
            psyco.stop()

    for buf, scale in ((data, 2**63-1), (data, -2**63), (memoryview(data)[::2], 11),
                       (memoryview(data).cast("b"), 4), (list(data), 1.25)):
        assert f(buf, -300, 400, 255, scale) == masked(buf, -300, 400, 255, scale)

    seen = []
    class Scale(int):
        def __rmul__(self, value):
            seen.append(value)
            return 17
    assert f(iter([1, 2, 3]), 0, 3, 255, Scale(1)) == -34 and seen == [1, 2]


@verify
def test_mask_predicates_and_match_counts():
    from psyco.compiler import lower

    def count(data, mask, limit, step):
        total = 0
        for b in data:
            if (b & mask) != limit and b < 240:
                total -= step
        return total

    def skip(data, mask):
        total = 0
        for b in data:
            if b & mask:
                continue
            total += 1
        return total

    def masked(data, mask):
        total = 0
        for b in data:
            if 4 <= (b & mask):
                total -= b & 31
        return total

    def decrement(data):
        total = 0
        for b in data:
            if not b:
                total -= 1
        return total

    def either(data, mask):
        total = 0
        for b in data:
            if b & mask or b < 12:
                total += 1
        return total

    assert lower(either.__code__) is None
    funcs = (count, skip, masked, decrement)
    fast = [psyco.proxy(fn) for fn in funcs]
    assert [lower(fn.__code__)[0] for fn in funcs] == ["byte_count", "byte_count", "byte_loop", "byte_count"]
    for buf in (b"", bytes(range(256)) * 17, memoryview(bytes(range(130)))[1:]):
        for mask in (0, -1, 17, -(1 << 63)):
            for limit in (-1, 0, 1, 15, (1 << 63) - 1):
                args = [(buf, mask, limit, -3), (buf, mask), (buf, mask), (buf,)]
                for fn, optimized, operands in zip(funcs, fast, args):
                    before = psyco._psyco.native_stats()[1]
                    assert optimized(*operands) == fn(*operands)
                    assert psyco._psyco.native_stats()[1] > before

    seen = []
    class Mask(int):
        def __rand__(self, item):
            seen.append(item)
            return item & 1
    assert fast[1](iter((0, 1, 2)), Mask(1)) == 2 and seen == [0, 1, 2]
    assert fast[0](bytes(range(30)), -1, 1, 1 << 90) == -29 * (1 << 90)
    assert fast[1]((256, -2, -1), 256) == skip((256, -2, -1), 256)


@verify
def test_large_immutable_byte_reduction():
    def select(data, minimum, scale):
        total = 0
        for b in data:
            if b >= minimum:
                total += b * scale
        return total

    f = psyco.proxy(select)
    data = bytes([3]) * ((4 << 20) + 1)
    before = psyco._psyco.native_stats()[1]
    assert f(data, 2, 7) == len(data) * 21
    assert psyco._psyco.native_stats()[1] > before
    view = memoryview(b"prefix" + data + b"suffix")[6:-6]
    before = psyco._psyco.native_stats()[1]
    assert f(view, 2, 7) == len(data) * 21
    assert psyco._psyco.native_stats()[1] > before
    if not hasattr(psyco._psyco, "_set_compiler"):
        from psyco.portable_api import _large_byte_sum
        for unsupported in (memoryview(bytearray(data)).toreadonly(), view[::-1],
                            view.cast("b"), view.cast("B", (1, len(view)))):
            assert _large_byte_sum(select.__code__, None, (unsupported, 2, 7), 0) is NotImplemented
        def release(chunk, minimum, scale):
            view.release()
            return len(chunk)
        assert _large_byte_sum(select.__code__, release, (view, 2, 7), 0) is NotImplemented
        assert _large_byte_sum(select.__code__, None, (view, 2, 7), 0) is NotImplemented
    # Each partial sum fits int64; the end result needs a Python bigint.
    assert f(data, 2, 1 << 40) == len(data) * 3 * (1 << 40)


@verify
def test_filtered_scaled_bytes():
    def select(data, minimum, scale):
        total = 0
        for b in data:
            if b >= minimum:
                total += b * scale
        return total

    fast = psyco.proxy(select)
    data = bytes(range(256)) * 33
    for n in (0, 1, 4095, 4096, 4097, len(data) - 1):
        view = memoryview(data)[1:1+n]
        for minimum, scale in ((-1, 3), (128, -9), (255, 8), (256, -2), (2, 0)):
            before = psyco._psyco.native_stats()[1]
            assert fast(view, minimum, scale) == select(view, minimum, scale)
            assert psyco._psyco.native_stats()[1] > before
    for view in (memoryview(data).cast("b"), memoryview(data)[::3], list(data)):
        assert fast(view, -47, 4) == select(view, -47, 4)
    for cutoff, scale in ((3, 1 << 100), (4, -(1 << 58)), (1 << 100, 7), (-1, 0.5)):
        assert fast(data, cutoff, scale) == select(data, cutoff, scale)
    view = memoryview(data)
    view.release()
    try:
        fast(view, 0, 1)
    except ValueError:
        pass
    else:
        raise AssertionError("released memoryview")
    from psyco._loops import loop_plan
    def strict(data, minimum, scale):
        total = 0
        for b in data:
            if b > minimum:
                total += b * scale
        return total
    assert loop_plan(strict.__code__) is None
    assert psyco.proxy(strict)(bytes([5, 6]), 5, 3) == 18
    if hasattr(psyco._psyco, "_set_compiler"):
        # Fresh code has never run. The first sufficiently large call selects
        # this loop even with an otherwise unreachable call-count threshold.
        import types
        fn = types.FunctionType(select.__code__.replace(), globals())
        psyco.profile(threshold=100000)
        try:
            before = psyco._psyco.native_stats()[1]
            assert fn(b"small", 100, 2) == select(b"small", 100, 2)
            assert psyco._psyco.native_stats()[1] == before
            assert fn(memoryview(data), 255, -3) == -3 * 255 * 33
            assert psyco._psyco.native_stats()[1] == before + 1
        finally:
            psyco.stop()


@verify
def test_local_update_fusion():
    from psyco.compiler import lower

    def inc(x):
        x += 1
        return x

    def dec(x):
        x -= 1
        return x

    for fn, op, limit in (
        (inc, "inc_local", (1 << 63) - 1),
        (dec, "dec_local", -(1 << 63)),
    ):
        operations, _ = lower(fn.__code__)[0]
        assert (op, 0) in operations
        fast = psyco.proxy(fn)
        before = psyco._psyco.native_stats()[1]
        for value in (False, True, 0, -3, 1 << 40):
            result = fast(value)
            assert type(result) is int and result == fn(value)
        assert psyco._psyco.native_stats()[1] >= before + 5
        assert fast(limit) == fn(limit)
        assert fast(12) == fn(12)

    class Counter:
        def __iadd__(self, delta):
            return ("iadd", delta)

    assert psyco.proxy(inc)(Counter()) == ("iadd", 1)

    def maybe_unbound(flag):
        if flag:
            x = 4
        x += 1
        return x

    fast = psyco.proxy(maybe_unbound)
    assert fast(True) == 5
    try:
        fast(False)
    except UnboundLocalError:
        pass
    else:
        raise AssertionError("updating an unbound local")

    def joined(x, y, flag):
        x = y - 5 if flag else x + 1
        return x

    def different_local(x, y):
        y = x - 1
        return x + y

    for fn, args in (
        (joined, (10, 2, 1)),
        (joined, (3, 2, 0)),
        (different_local, (3, 0)),
    ):
        assert psyco.proxy(fn)(*args) == fn(*args)

    def inc_float(x):
        x += 1.0
        return x

    fast = psyco.proxy(inc_float)
    assert fast(3.5) == 4.5 and type(fast(3)) is float


@verify
def test_counter_loops():
    def down(unused, n):
        while n:
            n -= 1
        return n

    def up(n):
        while n:
            n += 2
        return n

    def accumulate(n):
        total = 0
        while n:
            total += n
            n -= 1
        return total

    fast_down, fast_up = psyco.proxy(down), psyco.proxy(up)
    before = psyco._psyco.native_stats()[1]
    assert fast_down(17, False) is False
    result = fast_down(17, True)
    assert type(result) is int and result == 0
    for n in (0, 2, 256, 1024):
        assert fast_down(-1, n) == down(-1, n)
        assert fast_up(-n) == up(-n)
    assert psyco._psyco.native_stats()[1] >= before + 10
    assert psyco.proxy(accumulate)(100) == 5050

    if not hasattr(psyco._psyco, "_set_compiler"):
        # The public-API backend replays loops after its 65,536-poll budget.
        before = psyco._psyco.native_stats()[1]
        assert fast_down(0, 65540) == 0
        assert psyco._psyco.native_stats()[1] == before


@verify
def test_chained_integer_comparisons():
    def bounds(n):
        hits = 0
        while n:
            if 3 < n < 8:
                hits += 1
            n -= 1
        return hits

    fast = psyco.proxy(bounds)
    before = psyco._psyco.native_stats()[1]
    for n in (1, 3, 4, 7, 8, 10, 1000):
        assert fast(n) == bounds(n)
    assert psyco._psyco.native_stats()[1] >= before + 7


@verify
def test_signed_compare_branches():
    inputs = (-(1 << 63), -1, 0, 1, (1 << 63) - 1)
    for operator in ("==", "!=", "<", "<=", ">", ">="):
        for condition in (f"x {operator} y", f"not (x {operator} y)"):
            fn = eval(f"lambda x, y: 7 if {condition} else 13")
            fast = psyco.proxy(fn)
            before = psyco._psyco.native_stats()[1]
            for x in inputs:
                for y in inputs:
                    assert fast(x, y) == fn(x, y)
            assert psyco._psyco.native_stats()[1] >= before + len(inputs) ** 2


@verify
def test_compare_with_shared_branch_target():
    # The conditional branch is also reachable without executing the compare.
    # Use the assembler entry point to exercise this specific graph on every
    # minor version using the public backend, independent of bytecode layout.
    if not hasattr(psyco._psyco, "_compile"):
        return

    def choose(flag, x, y):
        return x if flag and x < y else y

    operations = [
        ("load", 0),
        ("jfalse", 4),
        ("load", 1),
        ("jump", 7),
        ("load", 1),
        ("load", 2),
        ("lt", 0),
        ("jfalse", 10),
        ("constant", 0),
        ("ret", 0),
        ("constant", 1),
        ("ret", 0),
    ]
    fast = psyco._psyco._compile(choose.__code__, ((operations, (7, 13)), None))
    assert fast is not None
    for flag in (False, True):
        for x in (-1, 0, 1):
            for y in (-1, 0, 1):
                assert fast(flag, x, y) == (7 if (x if flag else x < y) else 13)


@verify
def test_counter_step_encoding():
    # Cover both 16-bit halves of an AArch64 signed counter increment.
    for step in (1, -2, 65536, -65537, 0x1234567, -0x1234567, (1 << 31) - 1):
        namespace = {}
        exec(
            f"def advance(n):\n    while n:\n        n += {step}\n    return n",
            namespace,
        )
        fast = psyco.proxy(namespace["advance"])
        before = psyco._psyco.native_stats()[1]
        assert fast(-3 * step) == 0
        assert fast(False) is False
        assert psyco._psyco.native_stats()[1] >= before + 2


@verify
def test_integer_truth_branches():
    def choose(x, y):
        if x:
            return x
        return y

    def keep(x, y):
        return (x and y) or x

    for fn in (choose, keep):
        fast = psyco.proxy(fn)
        for x in (0, True, -7, 1 << 40):
            for y in (False, 0, 17):
                assert fast(x, y) is fn(x, y)


@verify
def test_integers_and_operators():
    values = [
        -(1 << 63),
        -123,
        -2,
        -1,
        0,
        1,
        2,
        135,
        (1 << 63) - 1,
        1 << 150,
        False,
        True,
    ]
    for expr in (
        "a+b",
        "a-b",
        "a*b",
        "a&b",
        "a|b",
        "a^b",
        "-a",
        "~a",
        "not a",
        "a<b",
        "a<=b",
        "a==b",
        "a!=b",
        "a>=b",
        "a>b",
        "a and b",
        "a or b",
        "(a==b) ^ (a<=b)",
        "a//b",
        "a << b",
    ):
        fn = eval("lambda a,b:" + expr)
        p = psyco.proxy(fn)
        for a in values:
            for b in values:
                if expr == "a << b" and b > 160:
                    continue

                def observe(f):
                    try:
                        r = f(a, b)
                    except Exception as e:
                        return type(e), e.args
                    return type(r), r

                assert observe(p) == observe(fn), (expr, a, b, observe(p), observe(fn))
    for fn in (lambda x: x, lambda x: 987654):
        p = psyco.proxy(fn)
        value = int("9999999")
        assert p(value) is fn(value)


@verify
def test_floats_and_compilation_marker():
    def arithmetic(a, b):
        return -(a * b + a / b) - 0.5

    f = psyco.proxy(arithmetic)
    before = psyco._psyco.native_stats()[1]
    assert f(7.5, 2.0) == arithmetic(7.5, 2.0)
    assert psyco._psyco.native_stats()[1] > before
    for zero in [0.0, -0.0]:
        try:
            f(8.0, zero)
        except ZeroDivisionError:
            pass
        else:
            raise AssertionError("float zero division")

    def marker():
        return __in_psyco__

    p = psyco.proxy(marker)
    assert not marker() and p() is True
    marker.__globals__["__in_psyco__"] = "shadow"
    try:
        assert p() == "shadow"
    finally:
        del marker.__globals__["__in_psyco__"]
    import builtins

    builtins.__in_psyco__ = "in builtins"
    try:
        assert p() == "in builtins"
    finally:
        builtins.__in_psyco__ = False


@verify
def test_binding_and_python_semantics():
    def choices(a, b=2, *, k=3):
        return (a + b) * k

    p = psyco.proxy(choices)
    for f in [p, choices]:
        assert f(3, b=4, k=5) == 35
        assert f(3) == 15
    p.__defaults__ = (5,)
    p.__kwdefaults__ = {"k": 4}
    assert p(3) == 32 and choices(3) == 15
    original = choices.__code__
    psyco.bind(choices)
    assert choices(4, 3, k=2) == 14
    choices.__defaults__ = (7,)
    choices.__kwdefaults__ = {"k": 2}
    assert choices(3) == 20
    psyco.unbind(choices)
    assert choices.__code__ is original and choices(3) == 20
    for adapter in (psyco.bind, psyco.proxy):
        try:
            adapter(choices, 2)
        except NotImplementedError:
            pass
        else:
            raise AssertionError("unsupported recursive specialization depth")

    class Number(object):
        def __add__(self, other):
            return "called"

    assert psyco.proxy(lambda x, y: x + y)(Number(), 1) == "called"

    def unbound(x):
        if x:
            v = 4
        return v

    try:
        psyco.proxy(unbound)(0)
    except UnboundLocalError:
        pass
    else:
        raise AssertionError("unbound local")

    class C(object):
        def method(self, x):
            return x + 1

        @staticmethod
        def stat(x):
            return x * 2

    c = C()
    psyco.bind(C)
    assert c.method(2) == 3 and C.stat(4) == 8
    assert psyco.unproxy(psyco.proxy(c.method))(3) == 4
    psyco.unbind(C)


@verify
def test_keyword_dispatch_matches_python_binding():
    def total(a, /, b, c=3, *, d, e=5):
        return a + b * 2 + c * 3 + d * 5 + e * 7

    class Key(str):
        pass

    fast = psyco.proxy(total)

    def outcome(fn, args, kwargs):
        try:
            return fn(*args, **kwargs)
        except TypeError as error:
            return type(error), error.args

    calls = [
        ((1,), {"e": 6, "d": 4, "c": 3, "b": 2}),
        ((1,), {"b": 2, "d": 4}),
        ((1, 2, 3), {"e": 6, "d": 4}),
        ((1,), {Key("b"): 2, "d": 4}),
        ((), {"a": 1, "b": 2, "d": 4}),
        ((1, 2), {"b": 9, "d": 4}),
        ((1,), {"b": 2, "d": 4, "extra": 0}),
        ((1,), {"b": 2}),
        ((1, 2, 3, 4), {"d": 4}),
    ]
    for args, kwargs in calls:
        assert outcome(fast, args, kwargs) == outcome(total, args, kwargs)

    fast.__defaults__ = total.__defaults__ = (20,)
    fast.__kwdefaults__ = total.__kwdefaults__ = {"e": 30}
    for args, kwargs in calls:
        assert outcome(fast, args, kwargs) == outcome(total, args, kwargs)

    events = []

    def record(frame, event, arg):
        if frame.f_code is total.__code__ and event == "call":
            events.append(event)
        return record

    previous = sys.gettrace()
    sys.settrace(record)
    try:
        assert fast(1, b=2, d=4) == total(1, b=2, d=4)
    finally:
        sys.settrace(previous)
    # The frame JIT proxies clone the code object; check the portable guard.
    if not hasattr(psyco._psyco, "_set_compiler"):
        assert len(events) == 2


@verify
def test_function_defaults_and_builtins():
    class Defaults(tuple):
        def __getitem__(self, key):
            raise AssertionError("argument binding invoked tuple subclass")

        def __len__(self):
            raise AssertionError("argument binding invoked tuple subclass")

    class Keywords(dict):
        def get(self, *args):
            raise AssertionError("argument binding invoked dict subclass")

    def add(x=2, *, y=3):
        return x + y

    add.__defaults__ = Defaults((2,))
    add.__kwdefaults__ = Keywords(y=3)
    fast = psyco.proxy(add)
    assert fast() == add() == 5
    assert fast(y=5) == add(y=5) == 7
    psyco.bind(add)
    try:
        assert add() == 5
    finally:
        psyco.unbind(add)

    captured = {"value": 11}
    scope = {"__builtins__": captured, "offset": 2}
    exec("def outer(n):\n def read(): return value + offset + n\n return read", scope)
    read = scope["outer"](3)
    scope["__builtins__"] = {"value": 80}
    fast = psyco.proxy(read)
    assert fast.__globals__ is scope and fast.__builtins__ is captured
    assert fast() == read() == 16
    captured["value"] = 20
    scope["offset"] = 4
    assert fast() == read() == 27

    class Builtins(dict):
        def __getitem__(self, key):
            if key == "__in_psyco__":
                return "custom lookup"
            return super().__getitem__(key)

    scope = {"__builtins__": Builtins(__in_psyco__=False)}
    exec("def marker(): return __in_psyco__", scope)
    marker = scope["marker"]
    assert psyco.proxy(marker)() == marker() == "custom lookup"
    psyco.bind(marker)
    try:
        assert marker() == "custom lookup"
    finally:
        psyco.unbind(marker)


@verify
def test_late_numeric_proxy_exclusion():
    def divide(x, y):
        return x / y

    fast = psyco.proxy(divide)
    sibling = psyco.proxy(divide)
    before = psyco._psyco.native_stats()[1]
    assert fast(9, 2) == 4.5 and sibling(6, 2) == 3.0
    assert psyco._psyco.native_stats()[1] > before
    psyco.cannotcompile(fast)
    before = psyco._psyco.native_stats()[1]
    assert fast(9, 2) == 4.5
    assert psyco._psyco.native_stats()[1] == before
    assert sibling(9, 2) == 4.5
    assert psyco._psyco.native_stats()[1] > before
    assert psyco.unproxy(fast) is divide and psyco.unproxy(sibling) is divide


@verify
def test_disable_one_proxy():
    def marker():
        return __in_psyco__

    first = psyco.proxy(marker)
    second = psyco.proxy(marker)
    assert first() is True and second() is True
    psyco.cannotcompile(first)
    assert first() is False and second() is True
    assert psyco.unproxy(first) is marker
    third = psyco.proxy(marker)
    psyco.cannotcompile(second.__code__)
    assert second() is False and third() is True
    psyco.cannotcompile(marker)
    assert psyco.proxy(marker)() is False
    psyco.bind(marker)
    try:
        assert marker() is False
    finally:
        psyco.unbind(marker)


@verify
def test_rebind_replaced_code():
    def fn():
        return 1

    def updated():
        return __in_psyco__

    psyco.bind(fn)
    try:
        fn.__code__ = updated.__code__
        psyco.bind(fn)
        assert fn() is True
    finally:
        psyco.unbind(fn)
    assert fn.__code__ is updated.__code__ and fn() is False


@verify
def test_language_versions():
    # Parse only the snippets available in the running language version.
    cases = [
        (
            0,
            "def f(x, *, k=2):\n class A: pass\n vals={a:a*a for a in x}\n return vals[3]+k",
            ([1, 2, 3],),
            11,
        ),
        (
            0,
            "def f(x):\n def inner():\n  nonlocal x\n  x+=1\n inner()\n return x",
            (6,),
            7,
        ),
        (3, "def f(x):\n yield from x", ([1, 2],), [1, 2]),
        (
            5,
            "async def f(x):\n async def inner(): return x+1\n return await inner()",
            (4,),
            5,
        ),
        (6, "def f(x): return f'number={x!r}'", (3,), "number=3"),
        (
            6,
            "async def f(x):\n async def items():\n  for v in x: yield v\n return [i async for i in items()]",
            ([1, 2],),
            [1, 2],
        ),
        (8, "def f(x, /): return (y:=x+1)", (4,), 5),
        (9, "def f(x): return ({'a':1} | x)['a']", ({"a": 8},), 8),
        (
            10,
            "def f(x):\n match x:\n  case {'n': [a, *rest]} if a>0: return (a, rest)\n  case _: return None",
            ({"n": [3, 4]},),
            (3, [4]),
        ),
        (
            11,
            "def f(x):\n found=[]\n try: raise ExceptionGroup('group',[ValueError(x), TypeError(x)])\n except* ValueError as e: found.append(len(e.exceptions))\n except* TypeError as e: found.append(len(e.exceptions))\n return found",
            (3,),
            [1, 1],
        ),
        (
            12,
            "def f[T](x:T):\n type Pair = tuple[T,T]\n return x, Pair.__name__",
            (7,),
            (7, "Pair"),
        ),
        (
            13,
            "def f(x):\n d=locals()\n x+=1\n return d['x'],locals()['x']",
            (3,),
            (3, 4),
        ),
        (14, 'def f(x): return t"v={x}".interpolations[0].value', (6,), 6),
        (
            15,
            "lazy import sys\ndef f(x):\n marker=sentinel('missing')\n return [*g for g in x], frozendict(n=sys.version_info[0])['n'], marker is marker",
            ([[1], [2]],),
            ([1, 2], 3, True),
        ),
    ]
    for minor, source, args, expected in cases:
        if minor > sys.version_info[1]:
            continue
        namespace = {}
        exec(source, namespace)
        fn = namespace["f"]
        for f in (fn, psyco.proxy(fn)):
            value = f(*args)
            if hasattr(value, "__await__"):
                try:
                    value.send(None)
                except StopIteration as stop:
                    value = stop.value
                else:
                    raise AssertionError("unexpected coroutine suspension")
            elif hasattr(value, "__next__"):
                value = list(value)
            assert value == expected, (minor, value, expected)


@verify
def test_proxy_late_observers():
    # User-defined observers can override equality and truth tests.
    def ratio(x, y):
        return x / y

    fast = psyco.proxy(ratio)
    assert fast(9, 2) == 4.5
    calls = []

    class Observer:
        def __bool__(self):
            return False

        def __eq__(self, other):
            return True

        def __call__(self, frame, event, arg):
            if event == "call" and frame.f_code.co_name == ratio.__name__:
                calls.append(event)
            return self

    for install, current in ((sys.settrace, sys.gettrace), (sys.setprofile, sys.getprofile)):
        previous = current()
        calls.clear()
        install(Observer())
        try:
            assert fast(9, 2) == 4.5
        finally:
            install(previous)
        assert calls, install.__name__

    if hasattr(sys, "monitoring") and not hasattr(psyco._psyco, "_set_compiler"):
        mon = sys.monitoring
        for slot in range(6):
            if mon.get_tool(slot) is not None:
                continue
            calls.clear()
            mon.use_tool_id(slot, "psyco late observer")
            try:
                mon.register_callback(slot, mon.events.PY_START,
                                      lambda code, offset: calls.append(code))
                mon.set_local_events(slot, ratio.__code__, mon.events.PY_START)
                assert fast(9, 2) == 4.5
                assert ratio.__code__ in calls
            finally:
                mon.set_local_events(slot, ratio.__code__, 0)
                mon.register_callback(slot, mon.events.PY_START, None)
                mon.free_tool_id(slot)
    assert fast(9, 2) == 4.5


@verify
def test_profile_preserves_external_callback_identity():
    if hasattr(psyco._psyco, "_set_compiler"):
        return

    class Observer:
        comparisons = 0

        def __call__(self, frame, event, arg):
            pass

        def __eq__(self, other):
            self.comparisons += 1
            return True

    previous = sys.getprofile()
    observer = Observer()
    sys.setprofile(observer)
    try:
        try:
            psyco.profile()
        except psyco.error:
            assert sys.getprofile() is observer
            assert observer.comparisons == 0
        else:
            raise AssertionError("Psyco replaced the external profiler")
    finally:
        psyco.stop()
        sys.setprofile(previous)


@verify
def test_proxy_observers_after_freeing_tool_id():
    if not hasattr(sys, "monitoring") or hasattr(psyco._psyco, "_set_compiler"):
        return

    def ratio(x, y):
        return (x + 1) / y

    fast = psyco.proxy(ratio)
    mon = sys.monitoring
    slot = next(i for i in range(6) if mon.get_tool(i) is None)
    event = mon.events.PY_START
    for local in (False, True):
        calls = []

        def observe(code, offset):
            if code is ratio.__code__:
                calls.append(offset)

        mon.use_tool_id(slot, "psyco released observer")
        try:
            mon.register_callback(slot, event, observe)
            if local:
                mon.set_local_events(slot, ratio.__code__, event)
            else:
                mon.set_events(slot, event)
            mon.free_tool_id(slot)
            assert mon.get_tool(slot) is None

            expected = ratio(8, 2)
            expected_calls = calls[:]
            calls.clear()
            assert fast(8, 2) == expected
            assert calls == expected_calls, (local, calls, expected_calls)
        finally:
            if mon.get_tool(slot) is None:
                mon.use_tool_id(slot, "psyco observer cleanup")
            mon.set_local_events(slot, ratio.__code__, 0)
            mon.set_events(slot, 0)
            mon.register_callback(slot, event, None)
            mon.free_tool_id(slot)

    before = psyco._psyco.native_stats()[1]
    assert fast(8, 2) == 4.5
    assert psyco._psyco.native_stats()[1] == before + 1


@verify
def test_observability():
    calls = []
    p = psyco.proxy(xor_loop)

    def tracer(frame, event, arg):
        if event == "line" and frame.f_code.co_name == "xor_loop":
            calls.append(event)
        return tracer

    sys.settrace(tracer)
    try:
        assert p(5) == xor_loop(5)
    finally:
        sys.settrace(None)
    assert calls
    if hasattr(sys, "monitoring"):
        mon = sys.monitoring
        mon.use_tool_id(3, "psyco tests")
        events = []
        mon.register_callback(
            3, mon.events.PY_START, lambda code, offset: events.append(code.co_name)
        )
        try:
            mon.set_events(3, mon.events.PY_START)
            p(8)
            assert "xor_loop" in events
        finally:
            mon.set_events(3, 0)
            mon.free_tool_id(3)


if started_without_gil:

    @verify
    def test_shared_proxy_without_gil():
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        def arithmetic(x, y):
            return (x - y) * (x + y)

        fast = psyco.proxy(arithmetic)
        workers, rounds = 4, 256
        start = Barrier(workers, timeout=60)

        def worker(index):
            assert not gil_enabled()
            start.wait()
            for i in range(rounds):
                x, y = index * rounds + i + 1, i & 7
                assert fast(x, y) == arithmetic(x, y)
                assert fast(float(x), 0.5) == arithmetic(float(x), 0.5)
            # Replay on CPython after integer overflow in the native helper.
            assert fast(1 << 62, index) == arithmetic(1 << 62, index)

        before = psyco._psyco.native_stats()[1]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(worker, range(workers)))
        assert psyco._psyco.native_stats()[1] - before == 2 * workers * rounds


@verify
def test_threads_and_interrupts():
    import threading
    import signal

    p = psyco.proxy(xor_loop)
    results = []

    def worker():
        results.append(p(31))

    threads = [threading.Thread(target=worker) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [xor_loop(31)] * 4

    def spin(x):
        while x:
            x ^= 0
        return x

    f = psyco.proxy(spin)
    assert f(0) == 0

    class Interrupted(Exception):
        pass

    def interrupt(signum, frame):
        raise Interrupted()

    def increment(n):
        while n:
            n += 1
        return n

    loop = psyco.proxy(increment)
    assert loop(-1) == 0
    previous = signal.signal(signal.SIGALRM, interrupt)
    try:
        for target, arg in ((f, 1), (loop, 1), (loop, (1 << 63) - 1)):
            try:
                signal.setitimer(signal.ITIMER_REAL, 0.05)
                target(arg)
            except Interrupted:
                pass
            else:
                raise AssertionError("missed pending signal")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def auto_candidate(x):
    return x * 7 + 4


@verify
def test_automatic():
    before = psyco._psyco.native_stats()[1]
    psyco.full()
    try:
        for i in range(8):
            assert auto_candidate(i) == 7 * i + 4
    finally:
        psyco.stop()
    assert psyco._psyco.native_stats()[1] > before


def auto_marker():
    return __in_psyco__


@verify
def test_module_selection():
    import types

    first = types.ModuleType("scope_example")
    second = types.ModuleType("scope_example")
    # Sharing names and the actual code objects must not share eligibility.
    code = compile("def marker(): return __in_psyco__\ndef linear(x): return x * 9 + 1", "<scope>", "exec")
    for mod in (first, second):
        exec(code, vars(mod))
    explicit = psyco.proxy(second.marker)
    try:
        for mod, other, scope in ((first, second, first), (second, first, vars(second))):
            psyco.full(module=scope)
            for _ in range(3):
                mod.marker()
                other.marker()
                assert mod.linear(5) == other.linear(5) == 46
            assert mod.marker() and not other.marker() and explicit()
            before = psyco._psyco.native_stats()[1]
            assert other.linear(5) == 46 and psyco._psyco.native_stats()[1] == before
            assert mod.linear(5) == 46 and psyco._psyco.native_stats()[1] == before + 1
        psyco.profile(threshold=1, module=__name__)
        for _ in range(3):
            auto_marker()
        assert auto_marker() and not first.marker() and not second.marker()
        for bad, error in ((object(), TypeError), ("not_a_loaded_psyco_test_module", ValueError)):
            try:
                psyco.full(module=bad)
            except error:
                pass
            else:
                raise AssertionError(bad)
            assert auto_marker() and not first.marker()
        psyco.full()
        for _ in range(3):
            first.marker()
            second.marker()
        assert first.marker() and second.marker()
    finally:
        psyco.stop()
    assert not first.marker() and not second.marker() and explicit()


@verify
def test_scoped_first_file_loop():
    import types
    namespace = {}
    exec("def filtered(data, minimum, scale):\n"
         "    total = 0\n    for b in data:\n        if b >= minimum:\n"
         "            total += b * scale\n    return total", namespace)
    fn = namespace["filtered"]
    original = fn.__code__
    excluded = types.FunctionType(original, {})
    namespace["imported"] = excluded
    data = memoryview(bytes([1, 5]) * (1 << 22))[1:-1]
    psyco.profile(threshold=100000, module=namespace)
    try:
        before = psyco._psyco.native_stats()[1]
        assert fn(data, 2, 3) == ((1 << 22) - 1) * 15
        assert psyco._psyco.native_stats()[1] > before
        before = psyco._psyco.native_stats()[1]
        assert excluded(b"abc", 0, 1) == 294
        assert psyco._psyco.native_stats()[1] == before
    finally:
        psyco.stop()
    assert fn.__code__ is original


def promoted_marker():
    return __in_psyco__


@verify
def test_stop_and_restart_profiling():
    explicit = psyco.proxy(auto_marker)
    for _ in range(2):
        psyco.full()
        try:
            for _ in range(3):
                auto_marker()
                promoted_marker()
            assert auto_marker() is True and promoted_marker() is True
            psyco.bind(promoted_marker)
        finally:
            psyco.stop()
        try:
            assert auto_marker() is False
            assert promoted_marker() is True and explicit() is True
        finally:
            psyco.unbind(promoted_marker)
        assert promoted_marker() is False


if hasattr(psyco._psyco, "_set_compiler"):

    @verify
    def test_module_selection_on_warm_inlined_calls():
        outer = {}
        methods = {}
        exec("class Box:\n    def product(self): return self.x * self.y", methods)
        exec("def add(box, rhs): return box.product() + rhs", outer)
        box = methods["Box"]()
        box.x, box.y = 371, 175
        add = outer["add"]
        counter = psyco._psyco._inlined_arithmetic

        def check(inlined):
            for _ in range(3):
                assert add(box, 7) == 64932
            before = counter()
            assert add(box, 7) == 64932 and counter() - before == int(inlined)

        psyco.full()
        try:
            check(True)
            psyco.full(module=outer)
            check(False)
            psyco.bind(methods["Box"].product)
            try:
                check(True)
            finally:
                psyco.unbind(methods["Box"].product)
            check(False)
        finally:
            psyco.stop()

    @verify
    def test_inline_scalar_method():
        import math
        import struct

        class Box:
            def product(self):
                return self.x * self.y

        class Slots:
            __slots__ = ("x", "y")
            product = Box.product

        def add(box, rhs):
            return box.product() + rhs

        def subtract(rhs, box):
            return box.product() - rhs

        def multiply(box):
            return box.product() * 7

        def fraction(box):
            return box.product() * 0.25

        counter = psyco._psyco._inlined_arithmetic
        psyco.full()
        try:
            for cls in (Box, Slots):
                obj = cls()
                for x, y in ((371, 175), (371.5, -175.25)):
                    obj.x, obj.y = x, y
                    for _ in range(3):
                        assert add(obj, 5) == x * y + 5
                    before = counter()
                    assert add(box=obj, rhs=11) == x * y + 11
                    assert subtract(3, obj) == x * y - 3
                    assert multiply(obj) == x * y * 7
                    assert counter() == before + 3
                assert fraction(obj) == x * y * 0.25

            obj = Box()
            # A fused multiply-add would give a different last bit.
            obj.x, obj.y = 1.0 + 2.0**-27, 1.0 - 2.0**-27
            assert add(obj, -1.0) == 0.0
            obj.x, obj.y = -0.0, 3.0
            assert struct.pack("d", fraction(obj)) == struct.pack("d", -0.0)
            obj.x = float("inf")
            obj.y = 0.0
            assert math.isnan(add(obj, 2.0))

            def scale(box, rhs):
                return box.product() * rhs
            for n in (2**29 - 1, -(2**29 - 1), 2**83):
                obj.x = obj.y = n
                assert scale(obj, n) == n**3

            def sum_fields(self):
                return self.x + self.y
            def difference(self):
                return self.x - self.y
            obj.x, obj.y = 47, 18
            for replacement, expected in ((sum_fields, 66), (difference, 30)):
                Box.product.__code__ = replacement.__code__
                assert add(obj, 1) == expected
                before = counter()
                assert add(obj, 1) == expected and counter() == before + 1

            observed = []
            target = Box.product.__code__
            def profile(frame, event, arg):
                if frame.f_code is target:
                    observed.append(event)
            sys.setprofile(profile)
            try:
                assert add(obj, 1) == 30
            finally:
                sys.setprofile(None)
            assert observed == ["call", "return"]
            mon = sys.monitoring
            mon.use_tool_id(3, "psyco scalar method")
            try:
                mon.register_callback(3, mon.events.PY_START, lambda code, offset: observed.append(code))
                mon.set_local_events(3, target, mon.events.PY_START)
                before = counter()
                assert add(obj, 1) == 30 and counter() == before
                assert observed[-1] is target
            finally:
                mon.set_local_events(3, target, 0)
                mon.free_tool_id(3)

            class Tracked(int):
                def __sub__(self, other):
                    observed.append("sub")
                    return 20
            obj.x = Tracked(4)
            assert add(obj, 2) == 22 and observed[-1:] == ["sub"]

            class Right:
                def __radd__(self, left):
                    observed.append(left)
                    return 91
            obj.x = 47
            assert add(obj, Right()) == 91 and observed[-1] == 29
            del obj.y
            try:
                add(obj, 1)
            except AttributeError as exc:
                import traceback
                assert traceback.extract_tb(exc.__traceback__)[-1].name == "difference"
            else:
                raise AssertionError("missing field")
            obj.y = 18

            def read_x(owner):
                observed.append("getter")
                return 45
            Box.x = property(read_x)
            assert add(obj, 1) == 28 and observed.count("getter") == 1
            del Box.x
            assert add(obj, 1) == 30
            psyco.cannotcompile(target)
            before = counter()
            assert add(obj, 1) == 30 and counter() == before
            obj.product = lambda: 99
            assert add(obj, 1) == 100
            del obj.product
            Box.product = lambda self: 19
            assert add(obj, 1) == 20
        finally:
            psyco.stop()

    @verify
    def test_cold_field_selection():
        import builtins
        from psyco.fields import lower_frame

        def read(box):
            return box.width
        def area(box):
            return box.width * box.height

        ordinary_import = builtins.__import__
        def reject_disassembly(name, *args):
            if name in ("dis", "compiler"):
                raise AssertionError(name)
            return ordinary_import(name, *args)

        try:
            builtins.__import__ = reject_disassembly
            assert lower_frame(read.__code__) == ("read_fields", (("width", 0),), None)
            assert lower_frame(area.__code__) is None
        finally:
            builtins.__import__ = ordinary_import

    @verify
    def test_cold_closure_selection():
        def outer(value):
            def inner():
                return value
            return inner

        psyco.full()
        try:
            inner = outer(317)
            assert inner() == 317
            backend = psyco._psyco._code_backend
            assert backend(outer.__code__) is None and backend(inner.__code__) is None
        finally:
            psyco.stop()

    @verify
    def test_projected_method_calls():
        class Slots:
            __slots__ = ("a", "b")
            def pair(self):
                return self.a, self.b

        class Mixed(Slots):
            def pair(self):
                return self.a, self.other

        class Plain:
            def pair(self):
                return self.a, self.b

        def consume(obj):
            x, y = obj.pair()
            return x + y

        def consume_three(obj, scale):
            x, y, z = obj.triple()
            return scale + x * y + z

        def bound(fn):
            psyco.bind(fn)
            return fn

        for cls in (Slots, Mixed, Plain):
            bound(cls.pair)
        use = psyco.proxy(consume)
        classes = (Slots, Mixed, Plain)
        for cls in classes * 2:
            obj = cls()
            obj.a, obj.b = 1 << 70, 5
            if cls is Mixed:
                obj.other = 17
            for _ in range(3):
                assert use(obj) == consume(obj)
            before = psyco._psyco._elided_tuples()
            assert use(obj) == consume(obj)
            assert psyco._psyco._elided_tuples() > before
        p = Plain()
        p.a, p.b = 4.5, -2.0
        assert use(p) == 2.5
        p.pair = lambda: (2, 3)
        assert use(p) == 5
        del p.pair
        Plain.pair = lambda self: (self.b, self.b)
        assert use(p) == -4.0
        bound(Plain.pair)
        for _ in range(4):
            assert use(p) == -4.0
        def other(self):
            return (50, 1)
        Plain.pair.__code__ = other.__code__
        assert use(p) == 51

        class Triple:
            def triple(self):
                return self.x, self.y, self.z
        obj = Triple()
        obj.x, obj.y, obj.z = 123, 11, -1
        bound(Triple.triple)
        f = psyco.proxy(consume_three)
        for _ in range(3):
            assert f(obj, 17) == 1369
        before = psyco._psyco._elided_tuples()
        assert f(obj, 17) == 1369 and psyco._psyco._elided_tuples() > before
        del obj.y
        try:
            f(obj, 1)
        except AttributeError as exc:
            import traceback
            assert traceback.extract_tb(exc.__traceback__)[-1].name == "triple"
        else:
            raise AssertionError("unset field")

        visited = []
        class Callback:
            @property
            def a(self):
                visited.append(1)
                return 11
            b = 20
            def pair(self):
                return self.a, self.b
        bound(Callback.pair)
        for _ in range(4):
            assert use(Callback()) == 31
        assert visited == [1] * 4

        class Foreign:
            __slots__ = ("x", "y")
        class Incompatible:
            __slots__ = ("a", "b")
            x = Foreign.x
            def pair(self):
                return self.x, self.b
        bound(Incompatible.pair)
        obj = Incompatible()
        obj.a, obj.b = 13, 5
        for _ in range(3):
            try:
                use(obj)
            except TypeError:
                pass
            else:
                raise AssertionError("slot descriptor owner mismatch")

        obj = Slots()
        obj.a, obj.b = 7, 8
        import sys
        seen = []
        def trace(frame, event, arg):
            if event == "call":
                seen.append(frame.f_code.co_name)
            return trace
        sys.settrace(trace)
        try:
            assert use(obj) == 15
        finally:
            sys.settrace(None)
        assert "pair" in seen

    @verify
    def test_object_arithmetic_temporaries():
        class Record:
            pass
        rec = Record()
        def accumulate(obj, a, b):
            return obj.start + (a * b)
        fast = psyco.proxy(accumulate)
        import math
        for x, y, z in ((99, 23, 34), (1 << 180, 5, 1 << 80),
                        (-1.0, 1.0 + 2 ** -27, 1.0 - 2 ** -27),
                        (-0.0, -0.0, 1.0), (2.0, 3.0, float("inf"))):
            rec.start = x
            value = fast(rec, y, z)
            expected = accumulate(rec, y, z)
            assert type(value) is type(expected) and value == expected
            if not value:
                assert math.copysign(1, value) == math.copysign(1, expected)
        calls = []
        class Custom:
            def __mul__(self, other):
                calls.append(other)
                return 9
        rec.start = 4
        assert fast(rec, Custom(), 3) == 13 and calls == [3]

    @verify
    def test_leaf_identity_and_early_range_return():
        def identity(self, value=None):
            return value
        fast = psyco.proxy(identity)
        class Integer(int):
            pass
        for value in (Integer(999), object(), [], 1 << 300):
            assert fast(None, value=value) is value
        assert fast(None) is None

        class Stop:
            count = 12
            def ready(self, i):
                return i
            def first(self):
                for i in range(self.count):
                    if self.ready(i):
                        return i
                return -1
        psyco.bind(Stop)
        assert Stop().first() == 1
        Stop.count = 0
        assert Stop().first() == -1

    @verify
    def test_deep_scalar_expressions():
        # Exercise every temporary, both operand orders, and the instruction
        # budget boundary. A constant on the left also exercises unfused loads.
        info = psyco.cpu_features()
        for depth in (4, 5, 6, 7, 8, 15, 16, 17):
            for inner in ("(3 - x)", "(x * x)", "(x - 3)"):
                expr = inner
                for i in range(2, depth):
                    left = 'x' if i % 4 else str(i)
                    op = ('+', '*', '-')[i % 3]
                    expr = f"({left} {op} {expr})"
                fn = eval("lambda x: " + expr)
                fast = psyco.proxy(fn)
                for x in (0, 1, -1, 7, -23, (1 << 63) - 1, -(1 << 63), 1 << 90, True):
                    expected, actual = fn(x), fast(x)
                    assert type(expected) is type(actual) and expected == actual
                if inner == "(3 - x)":
                    expected_backend = "scalar" if depth <= info["scalar_int_registers"] else "numeric"
                    assert psyco._psyco._code_backend(fast.__code__, True) == expected_backend

        # The final result fits even when the fused operation overflows.
        for symbol in ("+", "-", "*"):
            fn = eval(f"lambda x: (x {symbol} 123456789) - (x {symbol} 123456789)")
            fast = psyco.proxy(fn)
            for x in (-(1 << 63), (1 << 63) - 1):
                assert fast(x) == fn(x) == 0

    @verify
    def test_scalar_calls_and_guards():
        import math

        # Four simultaneous register values, wide immediates and overflow in
        # an intermediate whose final mathematical result fits a machine word.
        def expression(x):
            return (x - 0x100000007) * (x * (x + 23))

        def cancel(x):
            return (x * 0x7000000000000000) - (x * 0x7000000000000000)

        for fn in (expression, cancel):
            fast = psyco.proxy(fn)
            for x in (3, -3, 0, 1, 0x100000007, -(1 << 62), 1 << 100, True):
                assert fast(x) == fn(x)
            assert fast(x=-7) == fn(-7)

        def real(x):
            return (x + 0.0) * (0.0 - x)

        fast = psyco.proxy(real)
        for x in (0.0, -0.0, -1.5, 1.5, float("inf"), float("-inf"), float("nan")):
            expected, got = real(x), fast(x)
            assert (math.isnan(got) and math.isnan(expected)) or (
                got == expected and math.copysign(1, got) == math.copysign(1, expected)
            )
        large = psyco.proxy(lambda x: x + 17)
        assert large(90000) is not large(90000)

        class Number(int):
            def __add__(self, other):
                return ("custom", other)

        assert large(Number(1)) == ("custom", 17)
        calls = []
        def observe(frame, event, arg):
            if event == "call" and frame.f_code is large.__code__:
                calls.append(event)
        sys.setprofile(observe)
        try:
            assert large(300) == 317
        finally:
            sys.setprofile(None)
        assert calls == ["call"]
        def replacement(x=5, *, factor=4):
            return x * factor
        large.__code__ = replacement.__code__
        large.__defaults__ = replacement.__defaults__
        large.__kwdefaults__ = replacement.__kwdefaults__
        assert large() == 20 and large(7, factor=3) == 21

    @verify
    def test_fused_field_updates_and_method_arguments():
        class Box:
            def __init__(self, x):
                self.x = x
            def pair(self, a, b):
                return a, b
            def echo(self, a):
                return a

        def update(left, right, value):
            left.x += 3
            right.x = left.x
            return right.pair(value, left.x)

        def relay(left, right):
            return right.echo(left.x)

        a, b = Box(5), Box(0)
        fast, echo = psyco.proxy(update), psyco.proxy(relay)
        assert fast(a, b, 9) == (9, 8)
        assert echo(a, b) == 8
        a.x = 1 << 100
        assert fast(a, b, 1) == (1, (1 << 100) + 3)
        b.pair = lambda x, y: (y, x)
        assert fast(a, b, 7) == ((1 << 100) + 6, 7)

        events = []
        class Descriptor:
            def __get__(self, obj, kind):
                events.append("read")
                return obj._x
            def __set__(self, obj, value):
                events.append("write")
                obj._x = value

        Box.x = Descriptor()
        a._x, b._x = 10, 0
        assert fast(a, b, 2) == (13, 2)
        assert events == ["read", "write", "read", "write", "read"]
        assert echo(a, b) == 13

    @verify
    def test_warmed_field_reads_preserve_observers_and_fallback():
        class Box:
            pass

        def read(box):
            return box.value

        box = Box()
        box.value = object()
        fast = psyco.proxy(read)
        before = psyco._psyco.native_stats()[1]
        assert fast(box) is box.value and fast(box) is box.value
        assert psyco._psyco.native_stats()[1] >= before + 2
        assert fast(box=box) is box.value

        monitor = sys.monitoring
        seen = []
        monitor.use_tool_id(4, "psyco-field-read-test")
        try:
            monitor.register_callback(4, monitor.events.PY_START, lambda code, offset: seen.append(code))
            monitor.set_local_events(4, fast.__code__, monitor.events.PY_START)
            assert fast(box) is box.value
            assert seen == [fast.__code__]
        finally:
            monitor.clear_tool_id(4)
            monitor.free_tool_id(4)

        # A descriptor must still see the Python caller frame on a guard miss.
        def value(self):
            assert sys._getframe(1).f_code is fast.__code__
            return 42

        Box.value = property(value)
        assert fast(box) == 42
        del Box.value
        box.__dict__ = {"value": object()}
        assert fast(box) is box.value
        psyco.cannotcompile(fast)
        before = psyco._psyco.native_stats()[1]
        assert fast(box) is box.value
        assert psyco._psyco.native_stats()[1] == before

        class Flags:
            def ready(self):
                return self.a and self.b

        def dispatch(flags):
            if flags.ready():
                return 1
            return 0

        flags = Flags()
        flags.a = flags.b = True
        psyco.bind(Flags.ready)
        assert flags.ready() is True
        fast_dispatch = psyco.proxy(dispatch)
        assert fast_dispatch(flags) == fast_dispatch(flags) == 1
        Flags.ready.__code__ = (lambda self: False).__code__
        assert fast_dispatch(flags) == 0

    @verify
    def test_object_field_plans():
        class State:
            pass

        state = State()
        state.a, state.b, state.c = False, True, object()
        choose = psyco.proxy(lambda s: s.a or (not s.b and s.c))
        read = psyco.proxy(lambda s: s.c)
        before = psyco._psyco.native_stats()[1]
        assert choose(state) is False
        state.b = False
        assert choose(state) is state.c and read(state) is state.c
        assert psyco._psyco.native_stats()[1] >= before + 3
        for text in ("s.a and not s.b and s.c", "not s.a or s.b or not s.c",
                     "not s.a and not s.b or s.c", "s.a or (s.b and not s.c)"):
            fn = eval("lambda s: " + text)
            fast = psyco.proxy(fn)
            for bits in range(8):
                state.a, state.b, state.c = (bool(bits & (1 << k)) for k in range(3))
                assert fast(state) is fn(state)
        del state.c
        state.b = False
        state.a = True
        assert choose(state) is True  # short-circuited missing field
        state.a = False
        try:
            choose(state)
        except AttributeError:
            pass
        else:
            raise AssertionError("missing field on the taken branch")
        seen = []

        class Flag:
            def __bool__(self):
                seen.append("bool")
                return True

        state.a = Flag()
        assert choose(state) is state.a and seen == ["bool"]
        State.c = property(lambda self: seen.append("property") or 17)
        assert read(state) == 17 and seen[-1] == "property"
        del State.c
        state.__dict__ = {"a": False, "b": False, "c": 23}
        assert choose(state) == 23

        def set_flags(s):
            s.a = True
            s.b = False
            return s

        change = psyco.proxy(set_flags)
        state = State()
        state.a, state.b = False, True
        before = psyco._psyco.native_stats()[1]
        assert change(state) is state and (state.a, state.b) == (True, False)
        assert psyco._psyco.native_stats()[1] > before
        def set_b(obj, value):
            seen.append((obj.a, value))
        State.b = property(lambda s: True, set_b)
        state.a = False
        assert change(state) is state and seen[-1] == (True, False)
        del State.b

        class Watched(State):
            def __setattr__(self, name, value):
                seen.append(name)
                super().__setattr__(name, value)

        assert type(change(Watched())) is Watched and seen[-2:] == ["a", "b"]

        class Previous:
            def __del__(self):
                seen.append(state.a)

        state.a, state.b = False, Previous()
        assert change(state) is state and seen[-1] is True

    @verify
    def test_slot_selections():
        from psyco.fields import lower_frame

        class Box:
            __slots__ = ("x", "y")

        def update(a, b):
            a.x = a.x if a.x > b.x else b.x
            a.y = a.y if a.y <= b.y else b.y
            return a

        assert lower_frame(update.__code__) == ("select_slots", (("x", ">"), ("y", "<=")), True)
        fast = psyco.proxy(update)
        a, b = Box(), Box()
        for x, y in ((1., 2.), (-0., 0.), (float("nan"), 0.), (2., float("nan"))):
            a.x = a.y = x
            b.x = b.y = y
            before = psyco._psyco.native_stats()[1]
            assert fast(a, b) is a
            assert a.x is (x if x > y else y) and a.y is (x if x <= y else y)
            assert psyco._psyco.native_stats()[1] > before
        a.x, b.x = 1., 4.
        del b.y
        try:
            fast(a, b)
        except AttributeError:
            pass
        else:
            raise AssertionError("missing slot")
        assert a.x is b.x  # Python completed this write before reading b.y.

        class Greater(float):
            def __gt__(self, other):
                seen.append("compare")
                return True

        seen = []
        a.x, b.x, b.y = Greater(1.), 9., 4.
        fast(a, b)
        assert seen == ["compare"] and type(a.x) is Greater
        Box.x = property(lambda obj: 2., lambda obj, value: seen.append(value))
        fast(a, b)
        assert seen == ["compare", 2.]

        def changed(a, b):
            a.x = a.y if a.x > b.x else b.x
            return a

        assert lower_frame(changed.__code__) is None

    @verify
    def test_argument_field_stores():
        from psyco.fields import lower_frame
        import weakref

        def assign(obj, a, b):
            obj.second = b
            obj.first = a
            return obj

        class Record:
            pass

        plan = lower_frame(assign.__code__)
        assert plan == ("write_arguments", (("second", 2), ("first", 1)), True)
        fast = psyco.proxy(assign)
        a, b = Record(), Record()
        seed = assign(Record(), a, b)
        obj = Record()
        before = psyco._psyco.native_stats()[1]
        assert fast(obj, a, b) is obj and obj.first is a and obj.second is b
        assert psyco._psyco.native_stats()[1] > before
        assert list(vars(obj)) == ["second", "first"]
        ref = weakref.ref(a)
        del a, seed
        assert ref() is obj.first
        observed = []

        class Previous:
            def __del__(self):
                observed.append(obj.second)

        obj.first = Previous()
        assert ref() is None
        assert fast(obj, None, 123) is obj and observed == [123]

        def reject(obj, value):
            observed.append((obj.second, value))
            raise ValueError("setter")

        Record.first = property(None, reject)
        try:
            fast(obj, 45, 67)
        except ValueError as err:
            assert err.args == ("setter",)
        else:
            raise AssertionError("missing setter exception")
        assert observed == [123, (67, 45)]

        def duplicate(obj, a, b):
            obj.first = a
            obj.first = b
        assert lower_frame(duplicate.__code__) is None

    @verify
    def test_polymorphic_predicate_sites():
        class Base:
            def ready(self):
                return self.active and not self.closed

        def select(item):
            if item.ready():
                return item.value
            return None

        instances = []
        for i in range(8):
            obj = type("Entry" + str(i), (Base,), {})()
            for j in range(i):
                setattr(obj, "padding" + str(j), j)
            obj.active, obj.closed, obj.value = True, False, i
            instances.append(obj)
        psyco.bind(Base.ready)
        try:
            fast = psyco.proxy(select)
            for i in range(32):
                for obj in instances:
                    obj.closed = (i + obj.value) % 3 == 0
                    assert fast(obj) == (None if obj.closed else obj.value)
            instances[2].ready = lambda: False
            assert fast(instances[2]) is None
            type(instances[3]).ready = lambda self: True
            instances[3].closed = True
            assert fast(instances[3]) == 3
        finally:
            psyco.unbind(Base.ready)

    @verify
    def test_guarded_global_index():
        import types

        class Holder:
            pass

        scope = {"holder": Holder()}
        exec("def item(i):\n t = holder.items[i]\n if t is None:\n  raise ValueError(i)\n return t", scope)
        item = psyco.proxy(scope["item"])
        scope["holder"].items = [object(), None, 43]
        before = psyco._psyco.native_stats()[1]
        assert item(0) is scope["holder"].items[0] and item(-1) == 43
        assert psyco._psyco.native_stats()[1] >= before + 2
        for key, expected in ((1, ValueError), (8, IndexError), (1.5, TypeError)):
            try:
                item(key)
            except expected:
                pass
            else:
                raise AssertionError(key)
        seen = []
        class Key:
            def __index__(self):
                seen.append("index")
                return 0
        assert item(Key()) is scope["holder"].items[0] and seen == ["index"]
        scope["holder"] = types.SimpleNamespace(items=(11,))
        assert item(0) == 11

    @verify
    def test_method_dispatch_and_invalidation():
        class Base:
            def method(self, n):
                return sys._getframe(1).f_code.co_name, n

        class Child(Base):
            pass

        def call(obj, n):
            return obj.method(n)

        obj = Child()
        fast = psyco.proxy(call)
        fast(obj, 1)
        before = psyco._psyco._method_entries()
        assert fast(obj, 2) == ("call", 2)
        assert psyco._psyco._method_entries() > before
        Base.method = lambda self, n: 3 * n
        assert fast(obj, 2) == 6
        obj.method = lambda n: ("shadow", n)
        assert fast(obj, 3) == ("shadow", 3)
        del obj.method
        Base.method = lambda self, n: n * 2
        assert fast(obj, 5) == 10
        seen = []
        Child.method = property(lambda s: seen.append("get") or (lambda n: n))
        assert fast(obj, 6) == 6 and seen == ["get"]
        del Child.method

        def raising(self, n):
            raise ValueError(n)

        Base.method = raising
        try:
            fast(obj, 7)
        except ValueError as exc:
            tb = exc.__traceback__
            assert tb.tb_next.tb_frame.f_code is fast.__code__
            assert tb.tb_next.tb_next.tb_frame.f_code is raising.__code__
        else:
            raise AssertionError("missing exception")
        traced = []
        def trace(frame, event, arg):
            if frame.f_code is fast.__code__:
                traced.append(event)
            return trace
        Base.method = lambda self, n: n
        before = psyco._psyco._method_entries()
        sys.settrace(trace)
        try:
            assert fast(obj, 8) == 8
        finally:
            sys.settrace(None)
        assert {"call", "line", "return"}.issubset(traced)
        assert psyco._psyco._method_entries() == before

    @verify
    def test_object_branches_calls_and_side_exits():
        class Node:
            def __init__(self, value, link=None):
                self.value = value
                self.link = link

            def add(self, amount):
                self.value += amount
                return self.value

        def visit(node):
            total = 0
            while node is not None:
                if node.value > 0:
                    total += node.add(1)
                node = node.link
            return total

        head = Node(2, Node(-1, Node(5)))
        fast = psyco.proxy(visit)
        fast(head)
        before = psyco._psyco.native_stats()[1]
        assert fast(head) == 11 and (head.value, head.link.link.value) == (4, 7)
        assert psyco._psyco.native_stats()[1] > before

        seen = []
        def change(node, other):
            node.value += 1
            return other.read(node.value)

        class Property:
            @property
            def read(self):
                seen.append(sys._getframe(1).f_code)
                return lambda v: v * 3

        fast = psyco.proxy(change)
        assert fast(head, Property()) == 15
        assert seen == [fast.__code__] and head.value == 5

        class Broken:
            def read(self, n):
                raise ArithmeticError(n)

        try:
            fast(head, Broken())
        except ArithmeticError as exc:
            assert exc.args == (6,)
            tb = exc.__traceback__.tb_next
            assert tb.tb_frame.f_code is fast.__code__
            assert tb.tb_next.tb_frame.f_code is Broken.read.__code__
        else:
            raise AssertionError("missing nested exception")
        assert head.value == 6

        def index(node, values, i):
            node.value = i
            values[i] = node
            return values[i].value

        get = psyco.proxy(index)
        values = [None, None]
        assert get(head, values, -1) == -1 and values[-1] is head
        try:
            get(head, values, 8)
        except IndexError:
            pass
        else:
            raise AssertionError("missing IndexError")
        assert head.value == 8

        def divide(node, n):
            node.value = n
            return node.value // (n - 2)

        div = psyco.proxy(divide)
        for n in (1, -15, 3, 2**100):
            assert div(head, n) == n // (n - 2)
        try:
            div(head, 2)
        except ZeroDivisionError:
            pass
        else:
            raise AssertionError("missing ZeroDivisionError")

    @verify
    def test_stream_grouped_rows():
        import csv
        import types

        def group(rows, wanted):
            totals = {}
            for category, status, amount in rows:
                if status == wanted:
                    totals[category] = totals.get(category, 0) + int(amount)
            return totals

        # A stopped monitoring session leaves new code with a stale version.
        sys.setprofile(lambda *args: None)
        sys.setprofile(None)
        cold = types.FunctionType(group.__code__.replace(), globals())
        psyco.profile(threshold=100000, module=__name__)
        try:
            before = psyco._psyco.native_stats()[1]
            assert cold(csv.reader(["a,ok,2", "a,ok,3"]), "ok") == {"a": 5}
            assert psyco._psyco.native_stats()[1] == before + 1
        finally:
            psyco.stop()
        fast = psyco.proxy(group)
        fast(iter(()), "ok")
        before = psyco._psyco.native_stats()[1]
        assert fast(csv.reader(["a,ok,17", "b,skip,0", "a,ok,-9"]), "ok") == {"a": 8}
        assert psyco._psyco.native_stats()[1] == before + 1

        records = ["a,ok, +1_000 ", "a,ok,-9_01", "z,skip,unused", "z,ok,  +00_2 "]
        psyco._psyco._diagnostics(True)
        try:
            assert fast(csv.reader(records), "ok") == {"a": 99, "z": 2}
        finally:
            stats = psyco._psyco._diagnostics(False)
        assert stats["stream_rows"] == 4 and stats["moved_fields"] == 12

        row = ["a", "ok", "9"]
        def shared():
            yield row
            assert row == ["a", "ok", "9"]
            row[:] = ["b", "ok", " -2_0 "]
            yield row
        psyco._psyco._diagnostics(True)
        try:
            assert fast(shared(), "ok") == {"a": 9, "b": -20}
        finally:
            stats = psyco._psyco._diagnostics(False)
        assert row == ["b", "ok", " -2_0 "]
        assert stats["stream_rows"] == 2 and stats["moved_fields"] == 0

        for amount in ("", "  ", "+_", "_1", "1__0", "9_", "1 2", "1\x1c"):
            lines = iter([["a", "ok", "2"], ["b", "ok", amount], ["c", "ok", "5"]])
            try:
                fast(lines, "ok")
            except ValueError as exc:
                assert repr(amount) in str(exc)
            else:
                raise AssertionError(amount)
            assert next(lines) == ["c", "ok", "5"]

        # Losing a guard after consuming input must retain the live row and the running totals.
        events = []
        class Amount:
            def __int__(self):
                events.append("int")
                return 23
        def source():
            for n, amount in enumerate(("17", Amount(), "1_000", "１２", str(1 << 83))):
                events.append(n)
                yield ["a", "ok", amount]
        assert fast(source(), "ok") == {"a": 17 + 23 + 1000 + 12 + (1 << 83)}
        assert events == [0, 1, "int", 2, 3, 4]

        def finalizers(fn):
            seen = []
            class Text(str):
                def __del__(self):
                    seen.append(str(self))
            def rows():
                yield ["a", "ok", " 1_0 "]
                yield ["a", "ok", Text("3")]
                seen.append("next")
                yield ["b", "ok", "4"]
            result = fn(rows(), "ok")
            return result, seen
        assert finalizers(fast) == finalizers(group) == ({"a": 13, "b": 4}, ["next", "3"])

        scope = {"__builtins__": {"int": int}}
        rebound = psyco.proxy(types.FunctionType(group.__code__, scope))
        def rebind():
            yield ("a", "ok", "10")
            scope["int"] = lambda text: 7
            yield ("a", "ok", "10")
        assert rebound(rebind(), "ok") == {"a": 17}

        def inspect_frame():
            yield ["first", "ok", "4"]
            caller = sys._getframe(1)
            assert caller.f_code is fast.__code__
            assert caller.f_locals["amount"] == "4" and caller.f_locals["category"] == "first"
            caller.f_locals["totals"]["first"] = 100
            yield ["first", "ok", "2"]
        assert fast(inspect_frame(), "ok") == {"first": 102}

        lines = csv.reader(["a,ok,1", "too,short", "later,ok,3"])
        try:
            fast(lines, "ok")
        except ValueError:
            pass
        else:
            raise AssertionError("expected unpacking error")
        assert next(lines) == ["later", "ok", "3"]

        def broken():
            yield ["key", "ok", "2"]
            raise LookupError("reader failed")
        try:
            fast(broken(), "ok")
        except LookupError as exc:
            assert exc.args == ("reader failed",)
            assert exc.__traceback__.tb_next.tb_frame.f_code is fast.__code__
        else:
            raise AssertionError("missing reader exception")

    @verify
    def test_dot_field_guards_and_side_exits():
        import math
        import struct

        class Vec:
            def __init__(self, x, y, z):
                self.x, self.y, self.z = x, y, z

        def dot(a, b):
            return a.x * b.x + a.y * b.y + a.z * b.z

        def after_write(a, b, log):
            log.append(1)
            return a.x * b.x + a.y * b.y + a.z * b.z

        def less(a, value):
            if a.x < value:
                return 7
            return 11

        def divide(a, b):
            return a.x / b

        f, write, lt, div = map(psyco.proxy, (dot, after_write, less, divide))
        a, b = Vec(-0.0, -0.0, -0.0), Vec(2.0, 3.0, 4.5)
        for _ in range(3):
            before = psyco._psyco.native_stats()[1]
            assert struct.pack("d", f(a, b)) == struct.pack("d", -0.0)
            assert psyco._psyco.native_stats()[1] > before
        a.x, a.y, a.z = -1.0, 1.0 + 2**-27, 0.0
        b.x, b.y, b.z = 1.0, 1.0 - 2**-27, 1.0
        assert f(a, b) == 0.0
        a.y = float("nan")
        assert math.isnan(f(a, b))
        for v in (float("nan"), -0.0, 0.99, 1, 1 << 90):
            b.x = v
            assert lt(b, 1) == less(b, 1)
        b.x = 1.25
        assert div(b, 2) == 0.625
        errors = []
        for fn in (divide, div):
            try:
                fn(b, -0.0)
            except ZeroDivisionError as exc:
                errors.append(exc.args)
            else:
                raise AssertionError("division by zero")
        assert errors[0] == errors[1]

        log = []
        a.x, a.y, a.z = 2.0, 1.0, 3.0
        assert write(a, b, log) == dot(a, b) and log == [1]
        b.__dict__ = {"z": 3.0, "y": 2.0, "x": 1.0}
        assert f(a, b) == 13.0
        b = Vec(1.0, 2.0, 3.0)
        del b.y
        try:
            write(a, b, log)
        except AttributeError:
            pass
        else:
            raise AssertionError("missing field")
        assert log == [1, 1]

        accesses = []
        def observable(owner):
            accesses.append(owner)
            return 2.0
        Vec.y = property(observable)
        assert write(a, b, log) == 15.0
        assert log == [1, 1, 1] and accesses == [a, b]


    @verify
    def test_borrowed_numeric_fields():
        class Pair:
            pass
        def product(point):
            return point.x * point.y

        fast = psyco.proxy(product)
        pt = Pair()
        for a, b in ((301, 407), (32, -42), (2**90, 2), (-0.0, 2.5)):
            pt.x, pt.y = a, b
            assert fast(pt) == product(pt)
        events = []
        class Left:
            def __mul__(self, right):
                events.append(right)
                return right
            def __del__(self):
                events.append("finalized")
        pt.x = Left()
        def replace_left(owner):
            owner.x = 9
            return 6
        Pair.y = property(replace_left)
        assert fast(pt) == 6 and events == [6, "finalized"]

    @verify
    def test_partial_object_loop():
        import dis

        class State:
            def __init__(self):
                self.total = 0

            def step(self, value):
                self.total += value

        def walk(state, values, stop):
            for value in values:
                state.total += value
                if value == stop:
                    return {"total": state.total}
            return state.total

        fast = psyco.proxy(walk)
        state = State()
        fast(state, (), 5)
        assert psyco._psyco._code_backend(fast.__code__) == "object"
        for values in ([1, 2, 3], (1, 2, 3)):
            state.total = 0
            before = psyco._psyco.native_stats()[1]
            assert fast(state, values, 99) == 6
            assert psyco._psyco.native_stats()[1] == before + 1
            psyco._psyco._diagnostics(True)
            try:
                result = fast(state, values, 2)
            finally:
                stats = psyco._psyco._diagnostics(False)
            assert result == {"total": 9} and state.total == 9
            assert stats["object_exits"] == {dis.opmap["BUILD_MAP"]: 1}

        def adjust(owner, values):
            for value in values:
                owner.step(value)
            return owner.total

        fast = psyco.proxy(adjust)
        items = [1, 2]
        class Changes(State):
            def step(self, value):
                if value == 1:
                    items.append(4)
                if value == 2:
                    del items[0]
                super().step(value)
        assert fast(Changes(), items) == 3 and items == [2, 4]

        # Formatting resumes inside the loop with the iterator still live.
        def record(owner, values):
            for value in values:
                owner.total += 1
                if owner.total == 2:
                    owner.text = f"{value}"
            return owner.total

        class Formatted:
            def __format__(self, spec):
                assert state.total == 2
                return "once"
        state.total = 0
        record_fast = psyco.proxy(record)
        assert record_fast(state, (0, Formatted(), 0)) == 3 and state.text == "once"

    @verify
    def test_object_program_marker_and_rebinding():
        class Box:
            def measure(self, n):
                self.value = n
                return n + 1

        def call(box, n):
            box.value = n
            if __in_psyco__:
                return box.measure(n)
            return -1

        box = Box()
        fast = psyco.proxy(call)
        psyco.bind(Box.measure)
        try:
            assert call(box, 5) == -1
            fast(box, 5)  # A fresh code object may need its first RESUME in CPython.
            before = psyco._psyco.native_stats()[1]
            assert fast(box, 5) == 6
            assert psyco._psyco.native_stats()[1] > before
            assert psyco._psyco._code_backend(fast.__code__) == "object"
            def replace(self, n):
                self.value = n * 2
                return self.value
            Box.measure.__code__ = replace.__code__
            assert fast(box, 5) == 10 and box.value == 10
            call.__globals__["__in_psyco__"] = False
            try:
                assert fast(box, 5) == -1
            finally:
                del call.__globals__["__in_psyco__"]
        finally:
            psyco.unbind(Box.measure)

    @verify
    def test_object_walk_and_dynamic_fields():
        class Node:
            def __init__(self, link):
                self.link = link

        def tail(first):
            prev = first
            current = first.link
            while current is not None:
                prev = current
                current = prev.link
            return prev

        fast = psyco.proxy(tail)
        end = Node(None)
        first = end
        for _ in range(151):
            first = Node(first)
        assert fast(first) is end
        before = psyco._psyco.native_stats()[1]
        assert fast(first) is end
        assert psyco._psyco.native_stats()[1] > before
        seen = []
        class Special(Node):
            @property
            def link(self):
                seen.append(sys._getframe(1).f_code)
                return end

        first.link.link = object.__new__(Special)
        assert fast(first) is end and seen == [fast.__code__]
        first.__dict__ = {"link": end}
        assert fast(first) is end

    @verify
    def test_object_frame_monitoring_and_recursion():
        class Box:
            value = 0

        box = Box()
        def observed(box, callback):
            box.value = 1
            callback()
            box.value = 2
            return box.value

        fast = psyco.proxy(observed)
        assert fast(box, lambda: None) == 2
        monitoring = sys.monitoring
        tool = 4
        monitoring.use_tool_id(tool, "psyco-object-test")
        lines = []
        def start():
            monitoring.set_local_events(tool, fast.__code__, monitoring.events.LINE)
        try:
            monitoring.register_callback(tool, monitoring.events.LINE, lambda code, line: lines.append(line))
            assert fast(box, start) == 2
            assert fast.__code__.co_firstlineno + 3 in lines
        finally:
            monitoring.clear_tool_id(tool)
            monitoring.free_tool_id(tool)

        def descend(box, recurse):
            box.value += 1
            return recurse(box, recurse)

        recurse = psyco.proxy(descend)
        limit = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(70)
            try:
                recurse(box, recurse)
            except RecursionError:
                pass
            else:
                raise AssertionError("native recursive call ignored recursion limit")
        finally:
            sys.setrecursionlimit(limit)
        assert fast(box, lambda: None) == 2

    try:
        from concurrent import interpreters
    except ImportError:
        interpreters = None

    if interpreters is not None:

        @verify
        def test_frame_state_per_interpreter():
            import os

            path = os.path.dirname(os.path.dirname(psyco.__file__))
            fast = psyco.proxy(lambda x: x + 3)
            assert fast(4) == 7
            before = psyco._psyco.native_stats()
            other = interpreters.create()
            try:
                other.exec(
                    f"import sys; sys.path.insert(0, {path!r})\n"
                    "import psyco\n"
                    "assert psyco._psyco.native_stats() == (0, 0)\n"
                    "fast = psyco.proxy(lambda x: x - 2)\n"
                    "assert fast(5) == 3 and psyco._psyco.native_stats()[1] == 1"
                )
            finally:
                other.close()
            assert psyco._psyco.native_stats() == before
            assert fast(6) == 9


print(sys.version.split()[0], psyco._psyco.PROCESSOR, psyco._psyco.native_stats())
