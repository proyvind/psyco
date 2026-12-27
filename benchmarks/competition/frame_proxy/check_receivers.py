"""Exercise nested receivers and trace/profile hooks on the frame backend."""
from types import MethodType
import gc
import sys
from _weakref import ref

import psyco


class Receiver:
    def ratio(self, n, *, divisor):
        return n / divisor


def exercise():
    obj = Receiver()
    target = psyco.proxy(obj.ratio)
    fn = target.__func__
    fn.__wrapped__ = None
    owners = [False, 0, Receiver, obj, [], {}] * 6
    for depth in range(1, 33):
        wrapper = fn
        for owner in owners[:depth]:
            wrapper = MethodType(wrapper, owner)
        unwound = psyco.unproxy(wrapper)
        for owner in reversed(owners[:depth]):
            assert unwound.__self__ is owner
            unwound = unwound.__func__
        assert unwound is Receiver.ratio

    original = psyco.unproxy(target)
    events = []

    def record(frame, event, arg):
        if frame.f_code is original.__func__.__code__:
            events.append(event)
        return record

    for hook in (sys.settrace, sys.setprofile):
        events.clear()
        hook(record)
        try:
            for i in range(-128, 128):
                assert original(i, divisor=2.0) == i / 2.0
            try:
                original(3, divisor=0)
            except ZeroDivisionError:
                pass
            else:
                raise AssertionError("missing ZeroDivisionError")
        finally:
            hook(None)
        assert events.count("call") == events.count("return") == 257
        if hook is sys.settrace:
            assert events.count("exception") == 1
    return ref(obj), ref(fn)


if __name__ == "__main__":
    refs = exercise()
    gc.collect()
    assert all(r() is None for r in refs)
    print("32 receiver chains and 514 traced/profiled calls passed")
