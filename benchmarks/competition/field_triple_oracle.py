import itertools
import json
import psyco

def waiting(x):
    return x.holding or (not x.pending and x.waiting)

def runnable(x):
    return x.pending and x.waiting and not x.holding

class Value:
    def __init__(self, truth):
        self.truth = truth
        self.tests = 0

    def __bool__(self):
        self.tests += 1
        return self.truth

class Slots:
    __slots__ = ("holding", "pending", "waiting")

class Plain:
    pass

def instantiate(cls, tags):
    obj = cls()
    values = [Value(t == "truthy") if t in ("truthy", "falsey") else t for t in tags]
    obj.holding, obj.pending, obj.waiting = values
    return obj, values

def outcome(result, values):
    for index, value in enumerate(values):
        if isinstance(value, Value) and result is value:
            return "operand", index
    return type(result).__name__, result

samples = (None, False, True, 0, 1, "truthy", "falsey")
checks = 0
for f, cls in itertools.product((waiting, runnable), (Plain, Slots)):
    proxied = psyco.proxy(f)
    for tags in itertools.product(samples, repeat=3):
        py, a = instantiate(cls, tags)
        native, b = instantiate(cls, tags)
        assert outcome(f(py), a) == outcome(proxied(native), b)
        assert [v.tests for v in a if isinstance(v, Value)] == [v.tests for v in b if isinstance(v, Value)]
        checks += 1
print(json.dumps({"comparisons": checks, "receiver_shapes": 2, "predicates": 2}))
