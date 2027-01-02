import sys
import unittest

import psyco


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class ShadowedGlobal(unittest.TestCase):
    def test_profile_ignores_c_events(self):
        from psyco import portable_api as api

        if not hasattr(api._psyco, "_scoped_filter"):
            self.skipTest("native scoped filter unavailable")
        ns = {}
        exec("def add(x): return x + 1", ns)
        psyco.profile(module=ns)
        try:
            self.assertEqual(len([1, 2, 3]), 3)
            self.assertEqual(ns["add"](4), 5)
        finally:
            psyco.stop()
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

    def test_live_scope_and_restarted_filter(self):
        from psyco import portable_api as api

        a, b = {}, {}
        for scope in (a, b):
            exec("def add(x): return x + 0.5", scope)
        self.assertIsNone(sys.getprofile())
        try:
            psyco.profile(module=a)
            hook = sys.getprofile()
            self.assertIsNotNone(hook)
            for active, excluded in ((a, b), (b, a)):
                psyco.profile(module=active)
                self.assertIs(sys.getprofile(), hook)
                self.assertEqual(excluded["add"](3), 3.5)
                self.assertNotIn(excluded["add"], api._counts)
                self.assertEqual(active["add"](4), 4.5)
                self.assertEqual(api._counts[active["add"]][1], 1)
            psyco.stop()
            self.assertIsNone(sys.getprofile())
            psyco.profile()
            self.assertIs(sys.getprofile(), hook)
            for scope in (a, b):
                self.assertEqual(scope["add"](5), 5.5)
                self.assertIn(scope["add"], api._counts)
        finally:
            psyco.stop()

    def test_scoped_filter_only_for_matching_calls(self):
        from psyco import _psyco

        if not hasattr(_psyco, "_scoped_filter"):
            self.skipTest("no native scoped filter")
        ns = {"seen": []}
        exec("def record(ns, code, fn): seen.append(fn)\n"
             "def add(x): return x + 0.5\n"
             "def stream(): yield add(1)\n"
             "def var(*args): return args", ns)
        ns["_scope"] = ns
        hook = _psyco._scoped_filter(ns["record"])
        previous = sys.getprofile()
        try:
            sys.setprofile(hook)
            self.assertEqual(list(ns["stream"]()), [1.5])
            self.assertEqual(ns["var"](1), (1,))
            alias = ns.pop("add")
            self.assertEqual(alias(2), 2.5)
            ns["add"] = alias
            self.assertEqual(alias(3), 3.5)
            ns["_scope"] = {}
            self.assertEqual(alias(4), 4.5)
        finally:
            sys.setprofile(previous)
        self.assertEqual(ns["seen"], [alias, alias])
        with self.assertRaises(TypeError):
            _psyco._scoped_filter(None)

    def test_saved_hook_inactive_after_stop(self):
        # A second thread can retain the callback after stop() in this one.
        seen = []

        class Key:
            def __hash__(self):
                return hash("probe")

            def __eq__(self, other):
                seen.append(other)
                return False

        ns = {"getframe": sys._getframe}
        exec("def probe(): return getframe()", ns)
        frame = ns.pop("probe")()
        ns[Key()] = None
        psyco.profile(module=ns)
        try:
            hook = sys.getprofile()
            hook(frame, "call", None)
            self.assertEqual(seen, ["probe"])
        finally:
            psyco.stop()
        hook(frame, "call", None)
        self.assertEqual(seen, ["probe"])
