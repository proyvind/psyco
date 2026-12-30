import sys
import unittest

import psyco


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class ShadowedGlobal(unittest.TestCase):
    def test_alias_ignores_replacement_class_hook(self):
        class Replacement:
            @property
            def __class__(self):
                raise AssertionError("discovery inspected a replacement object")

        namespace = {}
        exec("def target(): return 42", namespace)
        alias = namespace["target"]
        namespace["target"] = Replacement()
        self.assertIsNone(sys.getprofile())
        psyco.profile(module=namespace)
        try:
            hook = sys.getprofile()
            self.assertIsNotNone(hook)
            self.assertEqual(alias(), 42)
            self.assertIs(sys.getprofile(), hook)
        finally:
            psyco.stop()

    def test_shared_code_does_not_bind_foreign_function(self):
        import types

        namespace = {"__name__": "origin"}
        exec("def add(a, b): return a + b", namespace)
        alias = namespace["add"]
        code = alias.__code__
        foreign = types.FunctionType(code, {"__name__": "other"})
        namespace["add"] = foreign
        psyco.full()
        try:
            self.assertEqual(alias(2, 0.5), 2.5)
            self.assertIs(foreign.__code__, code)
            namespace["add"] = alias
            self.assertEqual(alias(2, 0.5), 2.5)
            self.assertIsNot(alias.__code__, code)
        finally:
            psyco.stop()
