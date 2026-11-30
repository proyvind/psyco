"""Regression checks for the LP64 backends. Run with CPython 2.6."""
import os
import sys
import threading
import unittest

import psyco


def arithmetic(a, b):
    return (a + b, a - b, a * b, a & b, a | b, a ^ b,
            a < b, a == b, a >> 33, a << 33)


def countdown(n):
    checksum = 0
    while n:
        checksum ^= n
        n -= 1
    return __in_psyco__, checksum


def capture(fn, *args):
    try:
        value = fn(*args)
    except Exception, error:
        return type(error), error.args
    return type(value), value


class Native64Test(unittest.TestCase):

    def test_executes_native_blocks(self):
        self.assertEqual(psyco._psyco.PROCESSOR, os.uname()[4])
        before = psyco._psyco.native_stats()[1]
        compiled = psyco.proxy(countdown)
        self.assertEqual(compiled(1000), (True, 1000))
        self.assertTrue(psyco._psyco.native_stats()[1] > before)

    def test_machine_word_and_long_promotion(self):
        compiled = psyco.proxy(arithmetic)
        values = [-sys.maxint-1, -sys.maxint, -1, 0, 1,
                  (1 << 32) + 17, (1 << 62) - 1, sys.maxint, 1 << 90]
        for a in values:
            for b in values:
                expected = arithmetic(a, b)
                actual = compiled(a, b)
                self.assertEqual(actual, expected)
                self.assertEqual(map(type, actual), map(type, expected))

    def test_slices_and_c_status_returns(self):
        def compare(a, b):
            return a < b, a > b, a == b, a[1:3] == b[3:5]
        compiled = psyco.proxy(compare)
        for a in ['abcde', 'ab\xffcd', '123456789', '']:
            for b in ['zabcd', 'abcde', 'ab\0cd', '']:
                self.assertEqual(compiled(a, b), compare(a, b))

        def lookup(items, index):
            return items[index]
        compiled = psyco.proxy(lookup)
        for i in [-sys.maxint-1, -1, 0, 1 << 40, sys.maxint]:
            self.assertEqual(capture(compiled, ['x'], i), capture(lookup, ['x'], i))

        class BadTruth(object):
            def __nonzero__(self):
                raise ValueError('bad truth value')
        def truth(x):
            if x:
                return 1
            return 0
        self.assertEqual(capture(psyco.proxy(truth), BadTruth()),
                         (ValueError, ('bad truth value',)))

    def test_many_stack_slots(self):
        # A tuple with more than 255 live input-derived values needs the
        # full-width stack-offset operand in the specialization stream.
        namespace = {}
        body = ','.join('x + %d' % n for n in range(350))
        exec 'def many(x): return (%s)' % body in namespace
        fn = namespace['many']
        self.assertEqual(psyco.proxy(fn)(1 << 42), fn(1 << 42))

    def test_reentrant_calls(self):
        def outer(callback, value):
            return callback(value) + 3
        compiled = psyco.proxy(outer, 0)
        def callback(n):
            if n:
                return compiled(callback, n-1)
            return 1 << 43
        self.assertEqual(compiled(callback, 25), (1 << 43) + 26*3)

    def test_parallel_calls(self):
        compiled = psyco.proxy(countdown)
        results = []
        def run():
            results.append(compiled(2000))
        threads = [threading.Thread(target=run) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results, [(True, 2000)]*4)


if not hasattr(psyco._psyco, 'native_stats'):
    del Native64Test  # The original i386 and IVM backends have their own tests.

if __name__ == '__main__':
    unittest.main()
