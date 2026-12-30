import sys
import unittest

import psyco


@unittest.skipUnless(hasattr(sys, "monitoring") and
                     psyco.proxy.__module__ == "psyco.portable_api", "portable PEP 669")
class PortableMonitoring(unittest.TestCase):
    def test_late_local_monitoring(self):
        from psyco import portable_api

        def mixed(a, b):
            return a + b

        mon = sys.monitoring
        self.assertIsNotNone(portable_api._specialize(mixed))
        proxy = psyco.proxy(mixed)
        self.assertEqual(proxy(2, 0.5), 2.5)
        for tool in range(6):
            if mon.get_tool(tool) is not None:
                continue
            with self.subTest(tool=tool):
                seen = []
                mon.use_tool_id(tool, "")
                try:
                    mon.register_callback(tool, mon.events.PY_START,
                                          lambda code, offset: seen.append(code))
                    mon.set_local_events(tool, mixed.__code__, mon.events.PY_START)
                    self.assertEqual(proxy(2, 0.5), 2.5)
                    self.assertIn(mixed.__code__, seen)
                finally:
                    mon.set_local_events(tool, mixed.__code__, 0)
                    mon.register_callback(tool, mon.events.PY_START, None)
                    mon.free_tool_id(tool)
                self.assertEqual(proxy(2, 0.5), 2.5)
