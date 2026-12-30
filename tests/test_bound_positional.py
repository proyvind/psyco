import sys
import unittest

import psyco


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class BoundPositional(unittest.TestCase):
    def test_empty_keywords_and_trace(self):
        def add(a, b=0.5):
            return a + b

        code = add.__code__
        previous = sys.gettrace()
        seen = []

        def trace(frame, event, arg):
            if event == "call" and frame.f_code is code:
                seen.append(frame.f_locals["b"])

        psyco.bind(add)
        try:
            self.assertIsNot(add.__code__, code)
            self.assertEqual(add(2, **{}), 2.5)
            add.__defaults__ = (-0.25,)
            self.assertEqual(add(2), 1.75)
            self.assertEqual(add(2, b=1.5), 3.5)
            with self.assertRaises(TypeError):
                add(1, 2, b=3)
            sys.settrace(trace)
            self.assertEqual(add(2), 1.75)
        finally:
            sys.settrace(previous)
            psyco.unbind(add)
        self.assertEqual(seen, [-0.25])
        self.assertIs(add.__code__, code)
