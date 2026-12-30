from contextlib import nullcontext
import sys
import concurrent.futures as cf
import itertools
import threading
import unittest
import psyco


@unittest.skipUnless(psyco.proxy.__module__ == "psyco.portable_api", "portable only")
class BindingPlan(unittest.TestCase):
    def test_single_kwonly_default(self):
        from psyco import portable_api

        class Defaults(dict):
            def get(self, *args):
                raise AssertionError("CPython bypasses overridden get")

        def f(a, /, b=2, *, c=3):
            return a * b + c

        self.assertIsNotNone(portable_api._specialize(f))
        for call in (psyco.proxy(f), f):
            if call is f:
                f.__kwdefaults__ = {"c": 3}
                psyco.bind(f)
            try:
                self.assertEqual(call(2, 4), 11)
                call.__kwdefaults__["c"] = 7
                self.assertEqual(call(2, 4), 15)
                call.__kwdefaults__ = Defaults(c=11)
                self.assertEqual(call(2, 4), 19)
                self.assertEqual(call(2), 15)
                self.assertEqual(call(2, 4, c=5), 13)
                del call.__kwdefaults__["c"]
                with self.assertRaisesRegex(TypeError, "keyword-only"):
                    call(2, 4)
                call.__kwdefaults__ = None
                with self.assertRaisesRegex(TypeError, "keyword-only"):
                    call(2, 4)
            finally:
                call.__kwdefaults__ = {"c": 3}
                if call is f:
                    psyco.unbind(f)

    def test_matrix(self):
        def f(a, /, b=2, c=3, *, d=4, e=5):
            return a * b + c - d * e

        from psyco import portable_api

        self.assertIsNotNone(portable_api._specialize(f))
        p = psyco.proxy(f)

        def result(fn, args, kw):
            try:
                return fn(*args, **kw)
            except TypeError as exc:
                return str(exc)

        for defaults, kwdefaults in [
            ((2, 3), dict(d=4, e=5)),
            (None, None),
            ((7,), dict(e=9)),
            ((8, 9, 10), dict(d=None, e=False)),
        ]:
            f.__defaults__ = p.__defaults__ = defaults
            f.__kwdefaults__ = p.__kwdefaults__ = kwdefaults
            for size in range(5):
                args = tuple(range(size))
                for k in range(6):
                    for keys in itertools.permutations("abcdex", k):
                        kw = {key: i + 11 for i, key in enumerate(keys)}
                        self.assertEqual(result(f, args, kw), result(p, args, kw))
        p.__kwdefaults__["d"] = 37
        self.assertEqual(p(1, c=8, e=3), f(1, c=8, e=3))

        class Key(str):
            pass

        self.assertEqual(p(1, **{Key("c"): 8}, b=3, d=4, e=2), 1 * 3 + 8 - 8)

    def test_threads(self):
        self.run_workers(False)

    @unittest.skipIf(
        sys.version_info[:2] == (3, 13)
        and not getattr(sys, "_is_gil_enabled", lambda: True)(),
        "Concurrent defaults replacement crashes even standalone CPython 3.13t",
    )
    def test_concurrent_replacement(self):
        self.run_workers(True)

    def test_synchronized_replacement(self):
        self.run_workers(True, synchronized=True)

    def run_workers(self, replace, synchronized=False):
        guard = threading.RLock() if synchronized else nullcontext()

        def f(a, b=2, c=3, d=4):
            return a * b + c - d

        p = psyco.proxy(f)
        barrier = threading.Barrier(8)

        def worker(t):
            barrier.wait()
            for i in range(10000):
                with guard:
                    if replace and not t:
                        p.__defaults__ = (2, 3, 4 + i % 2)
                    elif i % 2:
                        self.assertEqual(p(t, d=i, b=t, c=3), t * t + 3 - i)
                    else:
                        self.assertIn(p(t, c=i), (t * 2 + i - 4, t * 2 + i - 5))

        with cf.ThreadPoolExecutor(8) as pool:
            list(pool.map(worker, range(8)))

    def test_plan_boundary(self):
        from psyco import portable_api

        for count in (16, 17):
            names = ["a%d" % i for i in range(count)]
            ns = {}
            exec("def f(" + ",".join(names) + "): return a0 * 3 - " + names[-1], ns)
            f = ns["f"]
            p = psyco.proxy(f)
            args = {name: i for i, name in reversed(list(enumerate(names)))}
            self.assertIsNotNone(portable_api._specialize(f))
            self.assertEqual(p(**args), f(**args))
            with self.assertRaises(TypeError):
                p(1, **args)
            args["unknown"] = args.pop("a0")
            with self.assertRaises(TypeError):
                p(**args)

    def test_partial_positional_defaults(self):
        def f(a, /, b=2, c=3, d=4):
            return a * b + c - d

        from psyco import portable_api

        native = portable_api._specialize(f)
        self.assertIsNotNone(native)
        self.assertEqual(native._with_defaults((2, 3, 4), 5, c=8), 14)
        self.assertIs(native._with_defaults((), 5, c=8), NotImplemented)
        self.assertIs(native._with_defaults((2, 3, 4), 5, a=2), NotImplemented)
        self.assertIs(native._with_defaults(None, 5, b=2), NotImplemented)
        proxy = psyco.proxy(f)

        def outcome(fn, args, kw):
            try:
                return fn(*args, **kw)
            except TypeError as exc:
                return str(exc)

        class Defaults(tuple):
            pass

        for defaults in (None, (), (9,), (8, 9), (2, 3, 4), (5, 6, 7, 8),
                         Defaults((2, 7, 8)), (2, 3, 0.5)):
            f.__defaults__ = proxy.__defaults__ = defaults
            for count in range(5):
                args = tuple(range(5, 5 + count))
                for size in range(1, 4):
                    for keys in itertools.permutations("abcdx", size):
                        kw = {k: i + 10 for i, k in enumerate(keys)}
                        self.assertEqual(outcome(f, args, kw), outcome(proxy, args, kw))

    def test_two_live_kwonly_defaults(self):
        from psyco import portable_api

        def f(a, /, *, scale=2, offset=3):
            return a * scale + offset

        self.assertIsNotNone(portable_api._specialize(f))
        for call in (psyco.proxy(f), f):
            if call is f:
                psyco.bind(f)
            try:
                call.__kwdefaults__ = {"offset": 0.5, "scale": 3}
                self.assertEqual(call(4), 12.5)
                call.__kwdefaults__["scale"] = -2
                self.assertEqual(call(4), -7.5)
                self.assertEqual(call(4, offset=1), -7)
                for defaults in (None, {}, {"scale": 2}, {"offset": 1}):
                    call.__kwdefaults__ = defaults
                    with self.assertRaises(TypeError):
                        call(4)
                    self.assertEqual(call(4, offset=3, scale=2), 11)
            finally:
                if call is f:
                    psyco.unbind(f)

    def test_ordered_suffix_and_fallback(self):
        from psyco import portable_api

        def mix(first, second, *, third):
            return first * second + third

        direct = portable_api._specialize(mix)
        self.assertEqual(direct(2, second=3, third=4), 10)
        self.assertEqual(direct(2, third=4, second=3), 10)
        self.assertEqual(direct(2, **{"".join(["sec", "ond"]): 3, "third": 4}), 10)
        self.assertIs(direct(2, first=3, third=4), NotImplemented)
        proxy = psyco.proxy(mix)
        self.assertEqual(proxy(2, second=3, third=0.5), 6.5)
        with self.assertRaises(TypeError):
            proxy(2, first=3, third=4)

    def test_vector_slot_permutations(self):
        from psyco import portable_api

        def encode(a, b, c, d):
            return ((a * 10 + b) * 10 + c) * 10 + d

        direct = portable_api._specialize(encode)
        proxy = psyco.proxy(encode)
        for n in range(5):
            args = (1, 2, 3, 4)[:n]
            for order in itertools.permutations(range(n, 4)):
                kw = {"abcd"[i]: i + 1 for i in order}
                with self.subTest(n=n, order=order):
                    self.assertEqual(direct(*args, **kw), 1234)
                    self.assertEqual(proxy(*args, **kw), encode(*args, **kw))
