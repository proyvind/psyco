import sys
import unittest

import psyco


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class ShadowedGlobal(unittest.TestCase):
    def test_alias_ignores_replacement_class_hook(self):
        class Replacement:
            @property
            def __class__(self):
                raise AssertionError("discovery inspected a replacement object")

        namespace = {}
        exec("def target(): return 42", namespace)
        alias = namespace["target"]
        namespace["target"] = Replacement()
        self.assertIsNone(sys.getprofile())
        psyco.profile(module=namespace)
        try:
            hook = sys.getprofile()
            self.assertIsNotNone(hook)
            self.assertEqual(alias(), 42)
            self.assertIs(sys.getprofile(), hook)
        finally:
            psyco.stop()
