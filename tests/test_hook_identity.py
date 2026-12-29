import sys
import unittest

import psyco


def add(a, b):
    return a + b


class Hook:
    def __init__(self):
        self.calls = 0

    def __call__(self, frame, event, arg):
        if event == "call" and frame.f_code is add.__code__:
            self.calls += 1
        return self

    def __bool__(self):
        return False

    def __eq__(self, other):
        raise AssertionError("unexpected hook comparison")


@unittest.skipUnless(psyco.proxy.__module__ == "psyco.portable_api", "portable only")
class HookIdentity(unittest.TestCase):
    def test_false_trace(self):
        proxy = psyco.proxy(add)
        hook = Hook()
        previous = sys.gettrace()
        try:
            sys.settrace(hook)
            self.assertEqual(proxy(2, 3), 5)
        finally:
            sys.settrace(previous)
        self.assertEqual(hook.calls, 1)

    def test_external_profiler(self):
        proxy = psyco.proxy(add)
        hook = Hook()
        previous = sys.getprofile()
        try:
            sys.setprofile(hook)
            self.assertEqual(proxy(2, 0.5), 2.5)
            with self.assertRaises(psyco.error):
                psyco.profile()
            self.assertIs(sys.getprofile(), hook)
        finally:
            sys.setprofile(previous)
        self.assertEqual(hook.calls, 1)
