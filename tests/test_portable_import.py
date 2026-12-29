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
