import unittest

import psyco


@unittest.skipUnless(psyco.proxy.__module__ == "psyco.portable_api", "portable only")
class TrailingDefault(unittest.TestCase):
    def test_replaced_defaults(self):
        def add(a=1, b=2, /):
            return a + b

        proxy = psyco.proxy(add)
        self.assertEqual(proxy(5), 7)
        self.assertEqual(proxy(), 3)
        proxy.__defaults__ = (0.5,)
        self.assertEqual(proxy(5), 5.5)
        self.assertEqual(proxy(5, 9), 14)
        for defaults in (None, ()):
            proxy.__defaults__ = defaults
            with self.assertRaises(TypeError):
                proxy(5)

    def test_keyword_only(self):
        def add(a=1, *, b=2):
            return a + b

        proxy = psyco.proxy(add)
        self.assertEqual(proxy(5), 7)
        self.assertEqual(proxy(5, b=8), 13)
        with self.assertRaises(TypeError):
            proxy(5, 8)
