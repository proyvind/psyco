"""Check the legacy branch integrations against the running CPython."""
import sys
import unittest
import psyco


def observe(f, *args):
    try:
        value = f(*args)
    except Exception, exc:
        return 'error', type(exc)
    return 'value', type(value), value


class LegacyBuiltinsTest(unittest.TestCase):
    def check_calls(self, f, cases):
        compiled = psyco.proxy(f)
        for args in cases:
            self.assertEqual(observe(f, *args), observe(compiled, *args), repr(args))

    def test_keywords_and_short_circuit(self):
        def call(d):
            return dict(answer=42, **d)
        self.check_calls(call, [({},), ({'other': 2},), ({'answer': 1},)])
        for source in ['x and y', 'x or y', 'x if y else z',
                       '[v for v in (x, y, z) if v]']:
            f = eval('lambda x,y,z: ' + source)
            self.check_calls(f, [(0, 3, 4), (2, 0, 4), (1, 2, 3), ('', None, 0)])
        if sys.version_info[:2] >= (2, 7):
            f = eval('lambda seq: {k:v for k,v in seq if k}')
            self.check_calls(f, [([(0, 100), (2, 7), (5, 6)],), ([],)])

    def test_hash_and_numeric_conversion(self):
        class HashError(object):
            def __hash__(self):
                raise ValueError('hash failed')
        self.check_calls(lambda x: hash(x), [(x,) for x in
                         ([], HashError(), -1, -19, sys.maxint, 'cached string', 7L)])
        self.check_calls(lambda x: hash(x + '!'), [('abc',), ('a' * 65,)])
        self.check_calls(lambda x: (int(x), float(x)), [(x,) for x in
                         (-1.5, 1.0e100, float('nan'), 123, '3', 'x')])

        class Integer(int):
            pass
        obj = Integer(6)
        self.assertTrue(type(psyco.proxy(lambda cls, x: cls(x))(Integer, 3)) is Integer)
        self.assertTrue(type(psyco.proxy(lambda x: int(x))(obj)) is int)

    def test_min_max_sum_and_iter(self):
        self.check_calls(lambda a,b: (min(a,b), max(a,b), min((a,b)), max((a,b))),
                         [(1, 2), (3, -5), ('a', 'z'), (0, 0)])
        self.check_calls(lambda a,b: min(a,b,key=abs), [(-5,3), (1, -1)])
        self.check_calls(lambda a,b,c: sum((a,b),c),
                         [(1, 2, 0), (sys.maxint, 1, 7), (3, 2, ''), (0.5, 0.125, 1)])
        self.check_calls(lambda x: sum(x), [([],), ((),), ((0.125, 1.0),)])
        self.check_calls(lambda a,b,c: pow(a,b,c), [(2,7,9), (2,3,None), (3,-1,4)])
        self.check_calls(lambda a,b: (pow(a,b), round(a,b)), [(2,3), (4,0), (1.25,1)])
        self.assertEqual(psyco.proxy(lambda seq: list(iter(seq)))([5, 6]), [5, 6])
        self.assertEqual(psyco.proxy(lambda f: list(iter(f, 0)))(iter([1, 2, 0]).next), [1, 2])

        class ListSubclass(list):
            def __getitem__(self, key):
                return 'override'
        seq = ListSubclass([1, 2])
        self.assertEqual(psyco.proxy(lambda x: iter(x).next())(seq), 1)
        self.assertTrue(psyco.proxy(lambda x: type(iter(x)))(seq) is type(iter(seq)))
        self.assertEqual(psyco.proxy(lambda x: [i for i in x])(seq), [1, 2])

        for fn in (lambda s: sum(s), lambda s: min(s), lambda s: max(s)):
            seen = []
            def stream():
                for x in (3,5,4):
                    seen.append(x)
                    yield x
            expected = fn((3,5,4))
            self.assertEqual(psyco.proxy(fn)(stream()), expected)
            self.assertEqual(seen, [3,5,4])


if __name__ == '__main__':
    unittest.main()
