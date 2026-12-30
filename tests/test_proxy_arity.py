import sys
import unittest

import psyco


@unittest.skipUnless(psyco.proxy.__module__ == "psyco.portable_api", "portable only")
class ProxyArity(unittest.TestCase):
    def test_alternating_shapes_under_profile(self):
        def add(a, /, b=2, *, c=3):
            return a + b + c

        proxy = psyco.proxy(add)
        calls = []

        def record(frame, event, arg):
            if event == "call" and frame.f_code is add.__code__:
                calls.append(event)

        previous = sys.getprofile()
        try:
            sys.setprofile(record)
            self.assertEqual(proxy(1), 6)
            with self.assertRaises(TypeError):
                proxy(1, 2, 3)
            self.assertEqual(proxy(1, c=0.5), 3.5)
        finally:
            sys.setprofile(previous)
        self.assertEqual(calls, ["call", "call"])
        self.assertEqual(proxy(1, 3, c=0.5), 4.5)
        with self.assertRaises(TypeError):
            proxy(1, 2, b=3)
        self.assertEqual(proxy(2), 7)
