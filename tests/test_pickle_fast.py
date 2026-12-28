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
    def test_binint1_scan_boundaries(self):
        for protocol in (4, 5):
            for size in (7, 8, 9, 15, 16, 17, 32):
                values = list(range(256 - size, 256))
                wire = _pickle.dumps(values, protocol)
                self.assertEqual(fast.loads(wire), _pickle.loads(wire))
                for index in range(size):
                    for value in (256, -1, [1, 2], False):
                        with self.subTest(protocol=protocol, size=size, index=index, value=value):
                            mixed = values.copy()
                            mixed[index] = value
                            wire = _pickle.dumps(mixed, protocol)
                            self.assertEqual(_pickle.dumps(fast.loads(wire), protocol), wire)

    def test_list_integer_widths(self):
        # Exercise the main loop and both rejection probes. Noncompact
        # values can still fit BININT, and larger ints require fallback.
        edge = 1 << sys.int_info.bits_per_digit
        values = (0, -1, 255, 256, 65535, 65536, edge - 1, edge,
                  1 - edge, -edge, 2**31 - 1, 2**31, -2**31,
                  -2**31 - 1, 2**100, -2**100, True)
        for proto in (4, 5):
            for value in values:
                for index in (0, 16, 31):
                    with self.subTest(proto=proto, value=value, index=index):
                        row = [0] * 32
                        row[index] = value
                        obj = [row, [value, 1]]
                        wire = _pickle.dumps(obj, proto)
                        self.assertEqual(fast.dumps(obj, proto), wire)
                        self.assertEqual(fast.loads(wire), obj)

    def test_short_flat_list_boundaries(self):
        data = [-1, 255, 256, 65535, 65536, -(2**31), 2**31 - 1, 0] * 3
        for proto in (4, 5):
            for size in (1, 2, 15, 16, 17):
                obj = data[:size]
                self.assertEqual(fast.dumps(obj, proto), _pickle.dumps(obj, proto))
            for value in (True, 2**80):
                obj = data[:15] + [value]
                self.assertEqual(fast.dumps(obj, proto), _pickle.dumps(obj, proto))
            sibling = [123, 456]
            obj = data[:14] + [sibling, sibling]
            wire = fast.dumps(obj, proto)
            self.assertEqual(wire, _pickle.dumps(obj, proto))
            result = fast.loads(wire)
            self.assertIs(result[-1], result[-2])
            obj = data[:15]
            obj.append(obj)
            wire = fast.dumps(obj, proto)
            self.assertEqual(wire, _pickle.dumps(obj, proto))
            result = fast.loads(wire)
            self.assertIs(result[-1], result)

    def test_list_writer_stop_boundary(self):
        # Header + three lists + 1633 BININTs + STOP take 8189 bytes.
        # Vary the first payload to place STOP on either side of the limit.
        for proto in (4, 5):
            for size, prefix in ((8191, [1]), (8192, [256]),
                                 (8193, [1, 2]), (8194, [-1])):
                with self.subTest(protocol=proto, size=size):
                    obj = [prefix + [-1] * 800, [-1] * 833]
                    wire = _pickle.dumps(obj, proto)
                    self.assertEqual(len(wire), size)
                    self.assertEqual(fast.dumps(obj, proto), wire)
                    self.assertEqual(fast.loads(wire), obj)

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

    def test_record_graphs(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            for form in ("record", "records", "shared", "nested"):
                row = {"id": 4, "price": 3.75, "ok": True}
                other = row.copy()
                obj = {"record": row, "records": [row, other],
                       "shared": [row, other, row],
                       "nested": {"left": row, "right": other, "again": row}}[form]
                for i in range(72):
                    row.update(id=i, price=-0.0 if i == 68 else i/7, ok=i % 2 == 0)
                    other.update(id=255-i, price=-i/11, ok=i % 3 == 0)
                    if i == 64:
                        before = native._graph_stats()
                    data = _pickle.dumps(obj, proto)
                    self.assertEqual(fast.dumps(obj, proto), data)
                    fresh = fast.loads(data)
                    self.assertEqual(fresh, obj)
                    self.assertEqual(_pickle.dumps(fresh, proto), data)
                    if form == "shared":
                        self.assertIs(fresh[0], fresh[2])
                        self.assertIsNot(fresh[0], fresh[1])
                    elif form == "nested":
                        self.assertIs(fresh["left"], fresh["again"])
                        self.assertIsNot(fresh["right"], fresh["left"])
                if before and before[0]:
                    after = native._graph_stats()
                    self.assertEqual((after[1]-before[1], after[2]-before[2]), (8, 8))

    def test_first_dump_after_read_training(self):
        import psyco._pickle_fast as native

        for proto in (4, 5):
            row = {"cold-id": 99, "cold-word": 65535, "cold-float": -0.0,
                   "cold-bool": False, "cold-none": None}
            for shared in (False, True):
                # A shared collection has two distinct rows. Keep it at
                # eight slots to exercise the scalar cutoff as well.
                if shared:
                    row = {k: v for k, v in row.items() if k != "cold-none"}
                source = [row, row.copy(), row] if shared else row
                wire = _pickle.dumps(source, proto)
                initial = native._graph_stats()
                for _ in range(48):
                    loaded = fast.loads(wire)
                    # Collections still require the key objects from the
                    # load that trained the plan.
                    if initial and native._graph_stats()[0] > initial[0]:
                        break
                if initial:
                    self.assertGreater(native._graph_stats()[0], initial[0])
                if shared:
                    self.assertIs(loaded[0], loaded[2])
                # Rejected shapes stay on the ordinary serializer. The
                # small writes still use the validated reader's frame.
                rejected = dict(row, **{"cold-word": 65536})
                rejected = [rejected, rejected.copy(), rejected] if shared else rejected
                self.assertEqual(fast.dumps(rejected, proto), _pickle.dumps(rejected, proto))
                before = native._graph_stats()
                updated = loaded[0] if shared else loaded
                updated["cold-id"] = 0
                updated["cold-word"] = 256
                updated["cold-float"] = float.fromhex("0x0.0000000000001p-1022")
                updated["cold-bool"] = True
                expected = _pickle.dumps(loaded, proto)
                # Cross the scalar warmup into the generated writer.
                for _ in range(10):
                    self.assertEqual(fast.dumps(loaded, proto), expected)
                if before and before[0]:
                    self.assertEqual(native._graph_stats()[1] - before[1], 10)

    def test_alternating_record_plans(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            for as_list in (False, True):
                # Same frame lengths, different fixed bytes and slot kinds.
                left = {"aa": 7, "bb": 2.5, "cc": True}
                right = {"xx": False, "yy": -0.0, "zz": 255}
                shapes = ([left, left.copy()], [right, right.copy()]) if as_list else (left, right)
                data = [_pickle.dumps(obj, proto) for obj in shapes]
                self.assertEqual(len(data[0]), len(data[1]))
                for _ in range(64):
                    for obj in shapes:
                        fast.dumps(obj, proto)
                before = native._graph_stats()
                for _ in range(32):
                    for obj, wire in zip(shapes, data):
                        self.assertEqual(fast.dumps(obj, proto), wire)
                        copy = fast.loads(wire)
                        self.assertEqual(_pickle.dumps(copy, proto), wire)
                        if as_list:
                            self.assertIsNot(copy[0], copy[1])
                if before and before[0]:
                    after = native._graph_stats()
                    self.assertEqual(tuple(b-a for a, b in zip(before, after)), (0, 64, 64))
                for i in range(4):
                    row = {"k%d" % i: i, "fresh": -1.25}
                    other = [row, row] if as_list else row
                    for _ in range(32):
                        self.assertEqual(fast.dumps(other, proto), _pickle.dumps(other, proto))
                for wire in data:
                    self.assertEqual(_pickle.dumps(fast.loads(wire), proto), wire)

    def test_independent_record_keys(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            original = {"a\0b": 7, "price": -0.0, "x" * 63: True}
            wire = _pickle.dumps(original, proto)
            for _ in range(48):
                fast.dumps(original, proto)
            before = native._graph_stats()
            for _ in range(32):
                fresh = _pickle.loads(wire)
                self.assertIsNot(next(iter(fresh)), next(iter(original)))
                self.assertEqual(fast.dumps(fresh, proto), wire)
            if before and before[0]:
                after = native._graph_stats()
                self.assertEqual(tuple(b-a for a, b in zip(before, after)), (0, 32, 0))
            class Text(str):
                def __reduce__(self):
                    return str, ("subclass",)
            for key in ("a\0c", "a\0b!", "a\0é", Text("a\0b")):
                different = {key: 7, "price": -0.0, "x" * 63: True}
                self.assertEqual(fast.dumps(different, proto), _pickle.dumps(different, proto))
            same = [original, original.copy()]
            for _ in range(48):
                fast.dumps(same, proto)
            separate = [original, _pickle.loads(wire)]
            self.assertNotEqual(_pickle.dumps(same, proto), _pickle.dumps(separate, proto))
            self.assertEqual(fast.dumps(separate, proto), _pickle.dumps(separate, proto))

    def test_load_trained_record_reuse(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            record = {"column%d" % j: j for j in range(16)}
            wire = _pickle.dumps(record, proto)
            for _ in range(48):
                fast.loads(wire)
            before = native._graph_stats()
            for _ in range(8):
                fresh = _pickle.loads(wire)
                for _ in range(4):
                    self.assertEqual(fast.dumps(fresh, proto), wire)
                decoded = fast.loads(wire)
                self.assertEqual(decoded, fresh)
                for a, b in zip(decoded, fresh):
                    self.assertIsNot(a, b)
            if before and before[0]:
                after = native._graph_stats()
                self.assertEqual(tuple(b-a for a, b in zip(before, after)), (0, 32, 8))
            # Equal prefix followed by a mismatched key, order or value.
            for other in (dict(record, column15=-1), dict(reversed(record.items())),
                          {**dict(list(record.items())[:-1]), "column16": 15}):
                self.assertEqual(fast.dumps(other, proto), _pickle.dumps(other, proto))
                self.assertEqual(fast.dumps(record, proto), wire)

    def test_polymorphic_records(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            # All of these field names share a length and suffix. Prefixes
            # 'a' and 'i' still collide on the low three bits of the hint.
            keys = ["", "x", "z" * 63]
            keys += ["%sield%02dx" % (prefix, i)
                     for i, prefix in enumerate("aaaaaaaaaibcd")]
            records = [{key: i, "price": -0.0, "enabled": True}
                       for i, key in enumerate(keys)]
            frames = [_pickle.dumps(d, proto) for d in records]
            for d, wire in zip(records, frames):
                for _ in range(20):
                    self.assertEqual(fast.dumps(d, proto), wire)
            before = native._graph_stats()
            for d, wire in zip(records, frames):
                a, b = fast.loads(wire), fast.loads(wire)
                self.assertEqual(a, d)
                self.assertEqual(fast.dumps(a, proto), wire)
                self.assertEqual(fast.dumps(d, proto), wire)
                for left, right in zip(a, b):
                    if len(left) > 1:
                        self.assertIsNot(left, right)
            if before and before[0]:
                after = native._graph_stats()
                self.assertEqual(tuple(b-a for a, b in zip(before, after)), (0, 32, 32))
            for d, wire in zip(records, frames):
                changed = dict(d, enabled=None)
                self.assertEqual(fast.dumps(changed, proto), _pickle.dumps(changed, proto))
                self.assertEqual(fast.loads(wire[:-3] + b"N" + wire[-2:]), changed)
                for length in (0, 1, 63, 64, 255):
                    short = wire[:15] + bytes([length])
                    with self.assertRaises(_pickle.UnpicklingError):
                        fast.loads(short)

            # A long run of unsupported inputs must not permanently
            # suppress a previously cached shape.
            changed = dict(d, enabled=[])
            for _ in range(80):
                self.assertEqual(fast.dumps(changed, proto), _pickle.dumps(changed, proto))
            for _ in range(32):
                self.assertEqual(fast.loads(frames[0]), records[0])
            if before and before[0]:
                self.assertGreater(native._graph_stats()[2], after[2])

    def test_scalar_plan_eviction(self):
        # Exceed the secondary cache capacity. First vary only the key bytes,
        # then vary the transfer offsets and the widths independently.
        for proto in (4, 5):
            for j in range(24):
                key = "key%02d" % j
                record = {key: j, "amount": -1.25, "enabled": True}
                if j >= 8:
                    record = {key + "x" * (j % 3): j, "amount": -1.25, "enabled": True}
                if j >= 16:
                    record = {key: -1.25, "amount": j, "enabled": False}
                wire = _pickle.dumps(record, proto)
                for _ in range(20):
                    if j % 2:
                        self.assertEqual(fast.dumps(record, proto), wire)
                    else:
                        self.assertEqual(fast.loads(wire), record)
                self.assertEqual(fast.dumps(record, proto), wire)
                self.assertEqual(_pickle.dumps(fast.loads(wire), proto), wire)

    def test_fresh_record_keys(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            for n in (2, 3, 5, 6, 16):
                keys = (["price", "i\x00d", "x", "", "z" * 63]
                        + ["field%d" % i for i in range(11)])[:n]
                row = dict(zip(keys, [-0.0, 255, False, 0, True] + list(range(11))))
                for obj in (row, [row, row.copy(), row],
                            {"left": row, "right": row.copy()}):
                    data = _pickle.dumps(obj, proto)
                    for _ in range(48):
                        fast.loads(data)
                    before = native._graph_stats()
                    a, b = fast.loads(data), fast.loads(data)
                    if before and before[0]:
                        self.assertEqual(native._graph_stats()[2] - before[2], 2)
                    self.assertEqual(_pickle.dumps(a, proto), data)
                    self.assertEqual(_pickle.dumps(b, proto), data)
                    if isinstance(obj, list):
                        self.assertIs(a[0], a[2])
                        for k, other in zip(a[0], a[1]):
                            self.assertIs(k, other)
                        a, b = a[0], b[0]
                    elif obj is not row:
                        self.assertIsNot(next(iter(a)), next(iter(b)))
                        a, b = a["left"], b["left"]
                    self.assertEqual(list(a), keys)
                    for k, other in zip(a, b):
                        self.assertEqual(a[k], b[k])
                        if len(k) > 1:
                            self.assertIsNot(k, other)
                    a.clear()
                    self.assertEqual(b, row)

    def test_single_record_key_identity(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            for key in ("", "x", "\x00", "id", "i\x00d", "z" * 63, "ø", "📦"):
                data = _pickle.dumps({key: True}, proto)
                for _ in range(32):
                    self.assertEqual(fast.loads(data), {key: True})
                before = native._graph_stats()
                a, b = fast.loads(data), fast.loads(data)
                ka, kb = next(iter(a)), next(iter(b))
                ref_a = next(iter(_pickle.loads(data)))
                ref_b = next(iter(_pickle.loads(data)))
                self.assertEqual(ka, key)
                self.assertEqual(a.pop(ref_a), True)
                self.assertEqual(b.pop(ref_b), True)
                self.assertEqual(ka is kb, ref_a is ref_b)
                if before and before[0] and key.isascii():
                    self.assertEqual(native._graph_stats()[2] - before[2], 2)

    def test_key_hash_and_lookup_after_unpack(self):
        for proto in (4, 5):
            for size in (2, 7, 8, 9, 15, 16, 17, 31, 32, 63):
                row = {chr(65 + i) + "\x00" * (size - 1): i for i in range(8)}
                wire = _pickle.dumps(row, proto)
                for _ in range(36):
                    restored = fast.loads(wire)
                reference = _pickle.loads(wire)
                for fresh, original in zip(list(restored), reference):
                    self.assertIsNot(fresh, original)
                    self.assertEqual(hash(fresh), hash(original))
                    self.assertEqual(restored.pop(original), reference[fresh])
                self.assertFalse(restored)

    def test_record_identity_collisions(self):
        # Retain 257 objects to force a collision in the 256-way filter.
        pool = [{"id": 1, "value": 2} for _ in range(257)]
        seen = {}
        for item in pool:
            bucket = (id(item) >> 6) & 255
            if bucket in seen:
                first, last = seen[bucket], item
                break
            seen[bucket] = item
        else:
            self.fail("expected a colliding pair")
        rows = [first] + [first.copy() for _ in range(62)] + [last]
        for protocol in (4, 5):
            for left, right in ((first, last), (first, first), (last, first)):
                rows[0], rows[-1] = left, right
                expected = _pickle.dumps(rows, protocol)
                for _ in range(40):
                    self.assertEqual(fast.dumps(rows, protocol), expected)
                decoded = fast.loads(expected)
                self.assertEqual(decoded[0] is decoded[-1], left is right)
                self.assertIsNot(decoded[0], decoded[1])

    def test_record_wire_offsets(self):
        import struct
        import psyco._pickle_fast as native

        # Shift the payloads across word and SIMD boundaries. Keep the
        # shape fixed while varying every scalar, including NaN payloads.
        for proto in (4, 5):
            for length in range(2, 18):
                def make(i, bits):
                    number = struct.unpack(">d", bytes.fromhex(bits))[0]
                    return {"x" * length: i, "f\x00p": number, "word": 65535 - i,
                            "flag": bool(i), "none": None}

                row = make(1, "8000000000000000")
                for collection in (False, True):
                    obj = [row, row.copy(), row] if collection else row
                    wire = _pickle.dumps(obj, proto)
                    for _ in range(48):
                        fast.loads(wire)
                    before = native._graph_stats()
                    for i, bits in ((0, "0000000000000001"), (255, "7ff8000000000001")):
                        other = make(i, bits)
                        obj = [other, other.copy(), other] if collection else other
                        wire = _pickle.dumps(obj, proto)
                        a, b = fast.loads(wire), fast.loads(wire)
                        self.assertEqual(_pickle.dumps(a, proto), wire)
                        if collection:
                            self.assertIs(a[0], a[2])
                            self.assertIsNot(a[0], a[1])
                            a, b = a[0], b[0]
                        for k, fresh in zip(a, b):
                            self.assertIsNot(k, fresh)
                            self.assertEqual(hash(k), hash(fresh))
                        self.assertEqual(struct.pack(">d", b["f\x00p"]).hex(), bits)
                    if before and before[0]:
                        self.assertEqual(native._graph_stats()[2] - before[2], 4)

    def test_single_field_records(self):
        import psyco._pickle_fast as native

        for protocol in (4, 5):
            records = [{"": 14}, {"x": -0.0}, {"column_a": 511},
                       {"column_b": True}, {"column_c": None}, {"x" * 63: 65535}]
            wires = [_pickle.dumps(record, protocol) for record in records]
            for record, wire in zip(records, wires):
                for _ in range(32):
                    self.assertEqual(fast.dumps(record, protocol), wire)
            before = native._graph_stats()
            for record, wire in zip(records, wires):
                first, second = fast.loads(wire), fast.loads(wire)
                self.assertEqual(_pickle.dumps(first, protocol), wire)
                self.assertEqual(fast.dumps(first, protocol), wire)
                self.assertEqual(second, record)
                if len(next(iter(record))) > 1:
                    self.assertIsNot(next(iter(first)), next(iter(second)))
            if before is not None:
                self.assertGreaterEqual(native._graph_stats()[2] - before[2],
                                        2 * len(records))
            # Retain the standard library path for nested or non-scalar shapes.
            shared = {"value": 18}
            for value in ({"wrapper": shared}, [shared, shared], {"object": []}):
                wire = _pickle.dumps(value, protocol)
                self.assertEqual(fast.dumps(value, protocol), wire)
                output = fast.loads(wire)
                self.assertEqual(output, value)
                if isinstance(value, list):
                    self.assertIs(output[0], output[1])

    def test_graph_binint2(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            row = {"first": 256, "flag": False, "ratio": -0.0,
                   "small": 255, "last": 65535}
            for obj in (row, [row, row.copy(), row], [row, row.copy()]):
                wire = _pickle.dumps(obj, proto)
                for _ in range(32):
                    self.assertEqual(fast.dumps(obj, proto), wire)
                before = native._graph_stats()
                for value in (257, 32768, 65534, 256):
                    row["first"] = value
                    expected = _pickle.dumps(obj, proto)
                    self.assertEqual(fast.dumps(obj, proto), expected)
                    out = fast.loads(expected)
                    self.assertEqual(out, obj)
                    self.assertEqual(_pickle.dumps(out, proto), expected)
                    if isinstance(obj, list):
                        if len(out) == 3:
                            self.assertIs(out[0], out[2])
                        self.assertIsNot(out[0], out[1])
                        self.assertIs(next(iter(out[0])), next(iter(out[1])))
                if before and before[0]:
                    after = native._graph_stats()
                    self.assertEqual(tuple(b-a for a, b in zip(before, after)), (0, 4, 4))
                # The reader accepts valid non-minimal BININT2 payloads.
                short = wire.replace(b"M\xff\xff", b"M\x01\x00")
                self.assertEqual(fast.loads(short), _pickle.loads(short))
                bad = wire.replace(b"M\xff\xff", b"\xff\xff\xff", 1)
                with self.assertRaises(_pickle.UnpicklingError):
                    fast.loads(bad)
                for value in (-1, 0, 255, 65536, 1 << 100, True, None):
                    row["first"] = value
                    self.assertEqual(fast.dumps(obj, proto), _pickle.dumps(obj, proto))
                row["first"] = 256

    def test_graph_guards(self):
        a = {"id": 1, "price": 3.0, "ok": True}
        b = a.copy()
        objs = [[a, b], [a, a], {"a": a, "b": b}, {"a": a, "b": a}]
        for trained in objs:
            for _ in range(48):
                fast.loads(fast.dumps(trained, 5))
            for obj in objs:
                data = _pickle.dumps(obj, 5)
                self.assertEqual(fast.dumps(obj, 5), data)
                x = fast.loads(data)
                self.assertEqual(_pickle.dumps(x, 5), data)
            for new in (256, -1, 1 << 200, True, 6.5, "str", [], None):
                a["id"] = new
                self.assertEqual(fast.dumps(trained, 5), _pickle.dumps(trained, 5))
            a["id"] = 1
        for _ in range(48):
            data = fast.dumps([a, b], 5)
            fast.loads(data)
        b["id"] = b.pop("id")
        self.assertEqual(fast.dumps([a, b], 5), _pickle.dumps([a, b], 5))
        b["id"] = b
        self.assertEqual(fast.dumps([a, b], 5), _pickle.dumps([a, b], 5))
        decoded = fast.loads(fast.dumps([a, b], 5))
        self.assertIs(decoded[1]["id"], decoded[1])
        b.clear()

    def test_graph_frame_validation(self):
        row = {"id": 4, "price": 3.75, "ok": True}
        data = _pickle.dumps([row] * 8, 5)
        for _ in range(64):
            fast.loads(data)
        def outcome(fn, value):
            try:
                return fn(value)
            except Exception as exc:
                return type(exc), str(exc)
        for i in range(len(data)):
            for value in (data[:i], data[:i]+b'!'+data[i+1:]):
                self.assertEqual(outcome(fast.loads, value), outcome(_pickle.loads, value))
        for value in (data.replace(b"id", b"ix"), data.replace(b"\x88", b"\x89"),
                      data + b"extra", data.replace(b"h\x01", b"h\x02")):
            self.assertEqual(outcome(fast.loads, value), outcome(_pickle.loads, value))

    def test_record_none_guards(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            for _ in range(32):
                fast.dumps({"counter": 1, "known": True}, proto)
            row = {"optional": None, "count": 7, "result": None}
            other = dict(row, optional=True, count=13)
            for obj in (row, [row, other, row], {"a": row, "b": other},
                        {"first": None, "last": None}):
                wire = _pickle.dumps(obj, proto)
                for _ in range(32):
                    self.assertEqual(fast.dumps(obj, proto), wire)
                before = native._graph_stats()
                value = fast.loads(wire)
                self.assertEqual(value, obj)
                self.assertEqual(fast.dumps(obj, proto), wire)
                if isinstance(obj, list):
                    self.assertIs(value[0], value[2])
                if before and before[0]:
                    after = native._graph_stats()
                    self.assertEqual((after[1] - before[1], after[2] - before[2]), (1, 1))

            # A one-byte substitution leaves the frame size unchanged.
            wire = _pickle.dumps(row, proto)
            self.assertEqual(wire[-3:], b"Nu.")
            for opcode, replacement in ((b"\x88", True), (b"\x89", False)):
                changed = wire[:-3] + opcode + wire[-2:]
                self.assertIs(fast.loads(changed)["result"], replacement)
                self.assertEqual(fast.dumps(dict(row, result=replacement), proto), changed)
            with self.assertRaises(_pickle.UnpicklingError):
                fast.loads(wire[:-3] + b"!" + wire[-2:])

    def test_graph_boolean_and_tail_guards(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            tails = set()
            for width in range(2, 18):
                # Slide both boolean opcodes across every block boundary.
                key = "x" * width
                row = {key: False, "end": True}
                wire = _pickle.dumps(row, proto)
                tails.add(len(wire) % 16)
                for _ in range(32):
                    fast.loads(wire)
                before = native._graph_stats()
                for left in (True, False):
                    for right in (True, False):
                        obj = {key: left, "end": right}
                        data = _pickle.dumps(obj, proto)
                        self.assertEqual(fast.dumps(obj, proto), data)
                        result = fast.loads(data)
                        self.assertIs(result[key], left)
                        self.assertIs(result["end"], right)
                if before and before[0]:
                    after = native._graph_stats()
                    self.assertEqual(after[2] - before[2], 4)
                # NONE is valid but must miss. Invalid opcodes must raise.
                for op in (b"\x88", b"\x89"):
                    changed = wire.replace(op, b"N")
                    self.assertEqual(fast.loads(changed), _pickle.loads(changed))
                    with self.assertRaises(_pickle.UnpicklingError):
                        fast.loads(wire.replace(op, b"!"))
                changed = wire.replace(b"end", b"fin")
                self.assertEqual(fast.loads(changed), _pickle.loads(changed))
                with self.assertRaises(_pickle.UnpicklingError):
                    fast.loads(wire[:-1] + b"!")
            self.assertEqual(tails, set(range(16)))

    def test_short_record_guard_boundary(self):
        import psyco._pickle_fast as native
        for proto in (4, 5):
            for size in (31, 32, 33):
                key = "x" * (size - 19)
                wire = _pickle.dumps({key: False}, proto)
                self.assertEqual(len(wire), size)
                for _ in range(32):
                    self.assertEqual(fast.loads(wire), {key: False})
                prior = native._graph_stats()
                toggled = _pickle.dumps({key: True}, proto)
                self.assertIs(fast.loads(toggled)[key], True)
                if prior and prior[0]:
                    self.assertEqual(native._graph_stats()[2], prior[2] + 1)
                for at in range(len(key)):
                    different = key[:at] + "y" + key[at + 1:]
                    changed = _pickle.dumps({different: False}, proto)
                    self.assertEqual(fast.loads(changed), _pickle.loads(changed))
                with self.assertRaises(_pickle.UnpicklingError):
                    fast.loads(wire[:-1] + b"!")

    def test_graph_boundaries(self):
        for n in (1, 2, 16, 17):
            keys = ["k" + str(i) for i in range(n)]
            for count in (1, 2, 16, 17, 64, 65):
                obj = [dict.fromkeys(keys, i) for i in range(count)]
                data = _pickle.dumps(obj, 5)
                for _ in range(40):
                    self.assertEqual(fast.dumps(obj, 5), data)
                    self.assertEqual(fast.loads(data), obj)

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
