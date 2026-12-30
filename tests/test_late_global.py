import unittest

import psyco


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class LateGlobal(unittest.TestCase):
    def test_method_becomes_global_during_profile(self):
        from psyco import portable_api

        scope = {}
        exec("class Item:\n    def step(self, x): return x + 0.5", scope)
        obj = scope["Item"]()
        fn = type(obj).step
        psyco.profile(module=scope, threshold=3)
        try:
            self.assertEqual(obj.step(2), 2.5)
            self.assertNotIn(fn, portable_api._counts)
            scope["step"] = None
            self.assertEqual(obj.step(3), 3.5)
            self.assertNotIn(fn, portable_api._counts)
            scope["step"] = fn
            self.assertEqual(obj.step(4), 4.5)
            self.assertIn(fn, portable_api._counts)
        finally:
            psyco.stop()
