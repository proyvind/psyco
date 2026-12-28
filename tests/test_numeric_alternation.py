import operator
import sys
import unittest

import psyco


class AlternationTest(unittest.TestCase):
    def test_selection_and_tracing(self):
        def add(a, b):
            return a + b

        def sub(a, b):
            return a - b

        for fn in (add, sub):
            psyco.bind(fn)
            self.addCleanup(psyco.unbind, fn)
        for i in range(512):
            self.assertEqual(add(i, 3), i + 3)
            self.assertEqual(sub(i, 3), i - 3)
        for a in (1.5, 2**63, -(2**70), True):
            for fn, op in ((add, operator.add), (sub, operator.sub)):
                self.assertEqual(fn(a, 1), op(a, 1))
                self.assertEqual(fn(b=1, a=a), op(a, 1))
        codes = (add.__code__, sub.__code__)
        events = []

        def trace(frame, event, arg):
            if event == 'call' and frame.f_code in codes:
                events.append(frame.f_code)

        previous = sys.gettrace()
        try:
            sys.settrace(trace)
            for _ in range(8):
                add(7, 2)
                sub(7, 2)
        finally:
            sys.settrace(previous)
        self.assertEqual(events, list(codes) * 8)
        add.__code__, sub.__code__ = sub.__code__, add.__code__
        self.assertEqual(add(7, 2), 5)
        self.assertEqual(sub(7, 2), 9)


if __name__ == '__main__':
    unittest.main()
