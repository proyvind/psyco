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

    def test_replacement_restarts_threshold(self):
        from psyco import portable_api

        def make(body):
            ns = {}
            exec("def target(a, b): return " + body, ns)
            return ns["target"]

        for hits in (1, 2):
            fn = make("str(a + b)")
            replacement = make("a + b").__code__
            psyco.profile(module=fn.__globals__, threshold=2)
            try:
                for _ in range(hits):
                    self.assertEqual(fn(2, 0.5), "2.5")
                fn.__code__ = replacement
                self.assertEqual(fn(2, 0.5), 2.5)
                self.assertIs(fn.__code__, replacement)
                self.assertEqual(fn(2, 0.5), 2.5)
                self.assertIn(fn, portable_api._bound)
            finally:
                psyco.stop()
            self.assertIs(fn.__code__, replacement)

    def test_restored_original_rebinds(self):
        ns = {}
        exec("def target(a, b): return a + b", ns)
        fn = ns["target"]
        original = fn.__code__
        psyco.full(module=ns)
        try:
            for _ in range(2):
                fn.__code__ = original
                self.assertEqual(fn(2, 0.5), 2.5)
                self.assertIsNot(fn.__code__, original)
        finally:
            psyco.stop()
        self.assertIs(fn.__code__, original)

    def test_explicit_unbind_keeps_attempt_marker(self):
        ns = {}
        exec("def target(a, b): return a + b", ns)
        fn = ns["target"]
        original = fn.__code__
        psyco.full(module=ns)
        try:
            self.assertEqual(fn(2, 0.5), 2.5)
            self.assertIsNot(fn.__code__, original)
            psyco.unbind(fn)
            self.assertEqual(fn(3, 0.5), 3.5)
            self.assertIs(fn.__code__, original)
        finally:
            psyco.stop()
