"""Check that disabling a proxy preserves equal-code siblings and code lifetime."""

import gc
import json
import sys
import weakref

import psyco


def divide(value, divisor):
    return value / divisor


def checked(proxy, expected_native):
    before = psyco._psyco.native_stats()[1]
    samples = (-9, -1, 0, 1, 9)
    assert tuple(proxy(value, 2) for value in samples) == tuple(divide(value, 2) for value in samples)
    assert psyco._psyco.native_stats()[1] - before == (len(samples) if expected_native else 0)


selected, sibling = psyco.proxy(divide), psyco.proxy(divide)
assert selected.__code__ == sibling.__code__ and selected.__code__ is not sibling.__code__
assert psyco.unproxy(selected) is psyco.unproxy(sibling) is divide
checked(selected, True)
checked(sibling, True)
selected_code = selected.__code__
ref = weakref.ref(selected_code)
psyco.cannotcompile(selected_code)
checked(selected, False)
checked(sibling, True)
del selected, selected_code
gc.collect()
assert ref() is None
checked(psyco.proxy(divide), True)
print(json.dumps({"runtime": sys.version.split()[0], "oracle": "CPython divide", "outcomes": 25,
                  "separate_code_identity": True, "exclusion_isolated": True, "released_code": True,
                  "native_path_verified": True}))
