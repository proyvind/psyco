"""Run against the installed wheel with matching CPython."""
import sys
import subprocess
import unittest
import random
import _pickle
import pickle
import psyco
import psyco.pickle as fast


class PickleTests(unittest.TestCase):
    def test_orders(self):
        for imports in ("import psyco, pickle", "import pickle, psyco",
                        "import psyco.pickle, pickle", "import cPickle, pickle"):
            subprocess.run([sys.executable, "-c", imports + """
import _pickle
assert pickle.dumps is not _pickle.dumps
assert pickle.loads is not _pickle.loads
import cPickle, psyco.pickle as p
assert cPickle is pickle
assert p.dumps is pickle.dumps and p.loads is pickle.loads
assert p.Pickler is _pickle.Pickler and p.Unpickler is _pickle.Unpickler
p.uninstall()
p.uninstall()
assert pickle.loads is _pickle.loads and pickle.dumps is _pickle.dumps
p.install()
p.install()
assert p.dumps is pickle.dumps
custom = lambda x: None
pickle.dumps = custom
p.uninstall()
p.install()
assert pickle.dumps is custom
"""], check=True, timeout=15)

    def test_alias_respects_uninstall(self):
        for imports in ("import pickle, psyco", "import psyco, pickle",
                        "import psyco.pickle, pickle"):
            subprocess.run([sys.executable, "-c", imports + """
import _pickle, importlib
from psyco import pickle as fast
fast.uninstall()
import cPickle
assert cPickle is pickle
assert cPickle.dumps is _pickle.dumps and cPickle.loads is _pickle.loads
importlib.reload(psyco)
assert pickle.dumps is _pickle.dumps and pickle.loads is _pickle.loads
fast.install()
assert cPickle.dumps is fast.dumps and cPickle.loads is fast.loads
"""], check=True, timeout=15)

    def test_restore_captured_originals(self):
        subprocess.run([sys.executable, "-c", """
import pickle, _pickle
originals = pickle.dumps, pickle.loads
import psyco.pickle as fast
_pickle.dumps = _pickle.loads = lambda *args: None
fast.uninstall()
assert (pickle.dumps, pickle.loads) == originals
fast.install()
assert pickle.dumps is fast.dumps and pickle.loads is fast.loads
assert pickle.loads(pickle.dumps({"nested": [1, 2]})) == {"nested": [1, 2]}
"""], check=True, timeout=15)

    def test_large_frames_and_memo(self):
        shared = {"payload": b"x" * 70000, "nested": [True, None, (2**80, -0.0)]}
        rows = [{"id": i, "ref": shared} for i in range(12000)]
        shared["back"] = rows
        for protocol in (4, 5):
            expected = _pickle.dumps(rows, protocol)
            self.assertEqual(fast.dumps(rows, protocol), expected)
            decoded = fast.loads(expected)
            self.assertEqual(decoded[-1]["id"], len(rows) - 1)
            self.assertIs(decoded[0]["ref"], decoded[-1]["ref"])
            self.assertIs(decoded[0]["ref"]["back"], decoded)
            for cut in (2, 11, 65536, len(expected) - 1):
                with self.assertRaises(Exception) as ref:
                    _pickle.loads(expected[:cut])
                with self.assertRaises(type(ref.exception)) as actual:
                    fast.loads(expected[:cut])
                self.assertEqual(str(actual.exception), str(ref.exception))

    def test_buffer_errors(self):
        external = []
        buf = pickle.PickleBuffer(bytearray(b"abc"))
        data = fast.dumps({"blob": buf}, 5, buffer_callback=external.append)
        self.assertEqual(external, [buf])
        self.assertIs(fast.loads(data, buffers=external)["blob"], buf)
        for kwargs in ({}, {"buffers": []}):
            with self.assertRaises(pickle.UnpicklingError) as ref:
                _pickle.loads(data, **kwargs)
            with self.assertRaises(pickle.UnpicklingError) as actual:
                fast.loads(data, **kwargs)
            self.assertEqual(str(actual.exception), str(ref.exception))

    def test_pure_python_without_accelerator(self):
        for imports in ("import psyco, pickle", "import pickle, psyco",
                        "import cPickle, pickle", "import psyco.pickle, pickle"):
            subprocess.run([sys.executable, "-c", """
import sys
sys.modules["_pickle"] = None
""" + imports + """
import psyco.pickle as fast
assert pickle.Pickler is pickle._Pickler
assert fast.dumps is pickle._dumps
assert fast.loads is pickle._loads
assert fast.loads(fast.dumps([1, 2])) == [1, 2]
fast.uninstall()
fast.install()
assert pickle.dumps is pickle._dumps
"""], check=True, timeout=15)

    def test_protocols(self):
        rng = random.Random(92515135)
        values = [[], [1], [True, None], [-1, 2**120], [1, 256], [0, 255, 256, 65535, 1], [65536, 0], [-2**31, 2**31-1, -1, 0],
                  [-2**31-1, 2**31], [1]*193+[-1]+[1]*63,
                  [1]*999, [2]*1000, [[1, 2] for _ in range(257)],
                  [[3]*900 for _ in range(8)], [0, 255], [1, 2, [5, 6], 4],
                  {"a": 1.2, "b": (b"abc", "æøå")}, set(range(27))]
        values.extend([[rng.randrange(256) for _ in range(rng.randrange(2, 30))]
                       for _ in range(rng.randrange(2, 12))] for _ in range(400))
        for obj in values:
            self.assertEqual(fast.dumps(obj), _pickle.dumps(obj))
            for protocol in (-1, None, *range(pickle.HIGHEST_PROTOCOL + 1)):
                expected = _pickle.dumps(obj, protocol)
                self.assertEqual(fast.dumps(obj, protocol), expected)
                self.assertEqual(fast.dumps(obj, protocol=protocol), expected)
                self.assertEqual(fast.loads(expected), obj)
                self.assertEqual(_pickle.loads(fast.dumps(obj, protocol)), obj)

    def test_pickled_functions_are_portable(self):
        for fn in (fast.dumps, fast.loads):
            payload = fast.dumps(fn, 5)
            self.assertNotIn(b"psyco", payload)
            self.assertIs(pickle.loads(payload), fn)
            subprocess.run([sys.executable, "-I", "-S", "-c",
                            "import pickle; assert pickle.loads(%r) is pickle.%s" %
                            (payload, fn.__name__)], check=True, timeout=15)

    def test_aliases(self):
        child = [1, 2]
        a = [child, child]
        a.append(a)
        b = fast.loads(fast.dumps(a))
        self.assertIs(b[0], b[1])
        self.assertIs(b, b[2])
        shared = fast.loads(fast.dumps([child, child]))
        self.assertIs(shared[0], shared[1])

    def test_reducers_once(self):
        calls = []
        class Custom(list):
            def __reduce_ex__(self, proto):
                calls.append(proto)
                return (list, ([4, 5],))
        self.assertEqual(fast.loads(fast.dumps([1, Custom()], 5)), [1, [4, 5]])
        self.assertEqual(calls, [5])

    def test_buffers(self):
        buf = pickle.PickleBuffer(bytearray(b"abcdef"))
        external = []
        payload = fast.dumps([buf], protocol=5, buffer_callback=external.append)
        self.assertIs(fast.loads(payload, buffers=external)[0], buf)
        self.assertEqual(fast.loads(memoryview(fast.dumps([1, 2]))), [1, 2])

    def test_partial_frames(self):
        def outcome(fn, data):
            try:
                return fn(data)
            except Exception as exc:
                return type(exc), str(exc)
        b = _pickle.dumps([[1, 2], [3, 4]], 5)
        for i in range(len(b)):
            for data in (b[:i], b[:i]+b'!'+b[i+1:], b+b[:i]):
                self.assertEqual(outcome(fast.loads, data), outcome(_pickle.loads, data))

    def test_args(self):
        for fn, args, kwargs in [(fast.dumps, ([1, 2],), {"protocol": 6}),
                                  (fast.loads, (), {"data": b''}),
                                  (fast.dumps, ([1, 2], 4), {"protocol": 5}),
                                  (fast.dumps, ([1, 2],), {"other": None})]:
            other = getattr(_pickle, fn.__name__)
            with self.assertRaises(Exception) as expected:
                other(*args, **kwargs)
            with self.assertRaises(type(expected.exception)) as actual:
                fn(*args, **kwargs)
            self.assertEqual(str(actual.exception), str(expected.exception))


if __name__ == '__main__':
    unittest.main()
