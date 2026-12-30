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

    @unittest.skipUnless(hasattr(sys, "monitoring"), "requires PEP 669")
    def test_late_local_monitor(self):
        def add(a, b):
            return a + b

        proxy = psyco.proxy(add)
        self.assertEqual(proxy(2, 0.5), 2.5)
        mon = sys.monitoring
        tool = next((i for i in reversed(range(6)) if mon.get_tool(i) is None), None)
        if tool is None:
            self.skipTest("no free monitoring ID")
        seen = []
        mon.use_tool_id(tool, "")
        try:
            mon.register_callback(tool, mon.events.LINE, lambda code, line: seen.append(code))
            mon.set_local_events(tool, add.__code__, mon.events.LINE)
            self.assertEqual(proxy(2, 0.5), 2.5)
            self.assertIn(add.__code__, seen)
        finally:
            mon.set_local_events(tool, add.__code__, 0)
            mon.register_callback(tool, mon.events.LINE, None)
            mon.free_tool_id(tool)
