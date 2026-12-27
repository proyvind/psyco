"""Compare constant-store planning and execution on a deterministic program grid."""
import hashlib
import itertools
import json

import psyco
from psyco.fields import lower_frame


class Plain:
    pass


class Watched:
    def __init__(self):
        object.__setattr__(self, "events", [])

    def __setattr__(self, name, value):
        self.events.append((name, value))
        object.__setattr__(self, name, value)


digest = hashlib.sha256()
count = 0
constants = (True, False, None)
for length, values, repeats, return_self in itertools.product(
        range(1, 9), itertools.product(constants, repeat=3), (False, True), (False, True)):
    names = [f"field{i % 2 if repeats else i}" for i in range(length)]
    payload = [values[i % len(values)] for i in range(length)]
    lines = ["def update(obj):"]
    lines.extend(f"    obj.{name} = {value!r}" for name, value in zip(names, payload))
    if return_self:
        lines.append("    return obj")
    namespace = {}
    exec("\n".join(lines), namespace)
    update = namespace["update"]
    expected = ("write_fields", tuple(zip(names, payload)), return_self)
    assert lower_frame(update.__code__) == expected
    native = psyco.proxy(update)
    for cls in (Plain, Watched):
        original, accelerated = cls(), cls()
        want, got = update(original), native(accelerated)
        assert (want is original) == return_self and (got is accelerated) == return_self
        assert return_self or got is want is None
        assert vars(accelerated) == vars(original)
        digest.update(repr((expected, vars(accelerated))).encode())
        count += 1
print(json.dumps(dict(comparisons=count, sha256=digest.hexdigest())))
