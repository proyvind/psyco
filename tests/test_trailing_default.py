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

    def test_multiple_defaults(self):
        def combine(a, b=2, c=3, d=4):
            return a * b + c - d

        proxy = psyco.proxy(combine)
        for args in [(7,), (7, 5), (7, 5, 6), (7, 5, 6, 8)]:
            self.assertEqual(proxy(*args), combine(*args))
        self.assertEqual(proxy(7, d=1), 16)
        proxy.__defaults__ = (0.5, 2)
        self.assertEqual(proxy(7, 5), 33.5)
        with self.assertRaises(TypeError):
            proxy(7)
        proxy.__defaults__ = None
        with self.assertRaises(TypeError):
            proxy(7, 5)

    def test_all_omitted(self):
        def add(a=19, b=23):
            return a + b

        proxy = psyco.proxy(add)
        self.assertEqual(proxy(), 42)
        proxy.__defaults__ = (2**53 + 1, -float(2**53))
        self.assertEqual(proxy(), 0.0)

    def test_final_keyword(self):
        def add(a, b=23):
            return a + b

        proxy = psyco.proxy(add)
        self.assertEqual(proxy(19, b=7), 26)
        self.assertEqual(proxy(19, **{"b": 0.5}), 19.5)
        self.assertEqual(proxy(b=23, a=19), 42)
        with self.assertRaises(TypeError):
            proxy(19, a=23)
        with self.assertRaises(TypeError):
            proxy(19, other=23)

    def test_final_parameter_positional_only(self):
        def add(a, b, /):
            return a + b

        with self.assertRaises(TypeError):
            psyco.proxy(add)(19, b=23)
