import json
import random
import struct
import sys

import psyco
from psyco.compiler import lower

randomizer = random.Random(680231)
edge = [-(1 << 63) - 1, -(1 << 63), -(1 << 63) + 1, -(1 << 53),
        -1, 0, 1, (1 << 53) + 1, (1 << 63) - 1, 1 << 63, False, True,
        -0.0, 0.0, 11.75, -11.75, float("inf"), float("-inf"), float("nan")]
signed = [randomizer.randrange(-(1 << 66), 1 << 66) for _ in range(224)]
compact = [randomizer.randrange(-(1 << 32), 1 << 32) for _ in range(224)]

def result(fn, x):
    value = fn(x)
    return type(value), struct.pack("d", value) if type(value) is float else value

compared = 0
for exponent in range(64):
    divisor = -(1 << exponent)
    around = [f * abs(divisor) + delta for f in (-2, -1, 0, 1, 2) for delta in (-1, 0, 1)]
    for expr in (f"x // {divisor}", f"x % {divisor}",
                 f"(x // {divisor} + x % {divisor} + 0.25) / 3"):
        original = eval("lambda x: " + expr)
        plan = lower(original.__code__)
        if plan is None:
            raise AssertionError((exponent, expr, "missing native plan"))
        fast = psyco.proxy(original)
        entries = psyco._psyco.native_stats()[1]
        assert result(fast, -9) == result(original, -9)
        is_mixed = "0.25" in expr
        used_native = psyco._psyco.native_stats()[1] > entries
        assert used_native == (not is_mixed or hasattr(psyco._psyco, "_set_compiler")), expr
        for value in edge + around + signed + compact:
            assert result(fast, value) == result(original, value), (expr, value)
            compared += 1
print(json.dumps({"version": sys.version.split()[0], "matched": compared, "divisors": 64}))
