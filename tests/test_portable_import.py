import subprocess
import sys
import unittest

import psyco


@unittest.skipUnless(psyco.proxy.__module__ == "psyco.portable_api", "portable only")
class PortableImport(unittest.TestCase):
    def test_lazy_functools_and_first_proxy(self):
        subprocess.run([sys.executable, "-c", """
import sys
loaded = "functools" in sys.modules
import psyco
assert ("functools" in sys.modules) == loaded

def add(a: int, b=2):
    "addition"
    return a + b

add.marker = object()
p = psyco.proxy(add)
assert p(3) == 5 and p(3, b=0.5) == 3.5
assert p.__wrapped__ is add and p.marker is add.marker
assert p.__doc__ == add.__doc__ and p.__annotations__ == add.__annotations__
assert psyco.unproxy(p) is add
"""], check=True, timeout=15)

    def test_prefix_excludes_resume_cache_only_matches(self):
        from psyco import portable_api

        def bits(data):
            total = 11
            for value in data:
                total += value.bit_count()
            return total

        self.assertFalse(bits.__code__.co_code.startswith(portable_api._GLOBAL_PREFIX))
        self.assertIsNotNone(portable_api._specialize(bits))
        self.assertEqual(psyco.proxy(bits)(b"\x03"), 13)

    def test_unsupported_global_does_not_load_compiler(self):
        subprocess.run([sys.executable, "-c", """
import sys
import psyco

class State:
    task = None

state = State()
def schedule():
    task = state.task
    while task is not None:
        task = task.next
    return task

def marker():
    return __in_psyco__

def add(a, b):
    return a + b

original = schedule.__code__
psyco.full(module=globals())
try:
    assert schedule() is None
    assert schedule.__code__ is original
    assert "psyco.compiler" not in sys.modules
    state.task = type("Task", (), {"next": None})()
    assert schedule() is None
    assert marker() is False
    assert marker() is True
    schedule.__code__ = add.__code__.replace(co_name="schedule")
    replacement = schedule.__code__
    assert schedule(2, .5) == 2.5
    assert schedule.__code__ is not replacement
finally:
    psyco.stop()
"""], check=True, timeout=15)
