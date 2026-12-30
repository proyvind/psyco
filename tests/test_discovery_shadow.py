import sys
import unittest

import psyco


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class ShadowedGlobal(unittest.TestCase):
    def test_discovery_rechecks_method_alias(self):
        from psyco import _psyco
        ns = {}
        exec("class C:\n    def step(self, i): return i + 1", ns)
        fn = ns["C"].step
        lookup = _psyco._discovery_target
        for value in (None, fn, 42, fn):
            ns["step"] = value
            self.assertIs(lookup(ns, fn.__code__), fn if value is fn else None)
        with self.assertRaises(TypeError):
            lookup(None, fn.__code__)

    def test_profile_restart_reuses_filter(self):
        namespace = {}
        self.assertIsNone(sys.getprofile())
        try:
            psyco.profile(module=namespace)
            hook = sys.getprofile()
            self.assertIsNotNone(hook)
            psyco.profile(module=namespace)
            self.assertIs(sys.getprofile(), hook)
            psyco.stop()
            self.assertIsNone(sys.getprofile())
            psyco.profile(module=namespace)
            self.assertIs(sys.getprofile(), hook)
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

        for hits in (1, 2, 5):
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

    def test_missed_target_can_be_collected(self):
        import gc
        import weakref

        ns = {}
        exec("def target(a, b): return str(a + b)", ns)
        ref = weakref.ref(ns["target"])
        psyco.profile(module=ns, threshold=1)
        try:
            for _ in range(5):
                self.assertEqual(ns["target"](2, 0.5), "2.5")
            del ns["target"]
            gc.collect()
            self.assertIsNone(ref())
        finally:
            psyco.stop()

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

    def test_discovery_tracks_late_publication(self):
        from psyco import _psyco
        ns = {}
        exec("def target(x): return x + 1", ns)
        fn = ns.pop("target")
        lookup = _psyco._discovery_target
        self.assertIsNone(lookup(ns, fn.__code__))
        ns["target"] = fn
        self.assertIs(lookup(ns, fn.__code__), fn)
        ns["target"] = object()
        self.assertIsNone(lookup(ns, fn.__code__))
        for source in ("def f(*args): pass", "def f(**kw): pass",
                       "def f(): yield 1", "async def f(): pass",
                       "async def f(): yield 1"):
            exec(source, ns)
            self.assertIsNone(lookup(ns, ns["f"].__code__))

    def test_profile_event_filter(self):
        from psyco import _psyco
        seen = []
        callback = _psyco._profile_filter(seen.append)
        marker = object()
        for event in ("return", "c_call", "c_return", "c_exception", "line"):
            callback(marker, event, None)
        self.assertEqual(seen, [])
        callback(marker, "call", None)
        self.assertEqual(seen, [marker])
        with self.assertRaises(TypeError):
            callback(marker)
        with self.assertRaises(TypeError):
            _psyco._profile_filter(None)

    def test_filter_skips_real_resumes(self):
        from psyco import _psyco

        def stream():
            yield 1
            yield 2

        def method(x):
            return x + 1

        seen = []
        callback = _psyco._profile_filter(lambda frame: seen.append(frame.f_code))
        previous = sys.getprofile()
        try:
            sys.setprofile(callback)
            result = [method(x) for x in stream()]
        finally:
            sys.setprofile(previous)
        self.assertEqual(result, [2, 3])
        self.assertNotIn(stream.__code__, seen)
        self.assertEqual(seen.count(method.__code__), 2)

    def test_method_can_be_published_during_profiling(self):
        ns = {}
        exec("class C:\n    def step(self, x): return x + 1", ns)
        obj = ns["C"]()
        fn = ns["C"].step
        from psyco import portable_api
        psyco.profile(module=ns, threshold=4)
        try:
            self.assertEqual(obj.step(2), 3)
            self.assertNotIn(fn, portable_api._counts)
            ns["step"] = fn
            self.assertEqual(obj.step(2.5), 3.5)
            self.assertEqual(portable_api._counts[fn][1], 1)
            del ns["step"]
            self.assertEqual(obj.step(4), 5)
            self.assertEqual(portable_api._counts[fn][1], 1)
        finally:
            psyco.stop()

    def test_event_name_storage(self):
        from psyco import _psyco
        seen = []
        callback = _psyco._profile_filter(seen.append)
        for name in ("", "cal", "callx", "cal\0", "cáll", "caλl", "ca🐍l"):
            callback(1, name, None)
        callback(2, "".join(("ca", "ll")), None)
        self.assertEqual(seen, [2])
