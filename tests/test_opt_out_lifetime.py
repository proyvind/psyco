"""Opt-out identity, weak lifetime and concurrent registration."""
from concurrent.futures import ThreadPoolExecutor
import gc
import threading
import unittest
import weakref

import psyco


@unittest.skipUnless(psyco.proxy.__module__ == "psyco.portable_api", "portable")
class OptOutLifetime(unittest.TestCase):
    def test_collection_and_replacement(self):
        from psyco import portable_api as api

        code = self.test_collection_and_replacement.__code__.replace()
        twin = code.replace()
        self.assertEqual(code, twin)
        key = id(code)
        ref = weakref.ref(code)
        psyco.cannotcompile(code)
        old = api._disabled[key]
        psyco.cannotcompile(code)
        # A delayed callback must not delete a newer registration.
        old.__callback__(old)
        self.assertTrue(api._is_disabled(code))
        self.assertFalse(api._is_disabled(twin))
        del code
        gc.collect()
        self.assertIsNone(ref())
        self.assertNotIn(key, api._disabled)

    def test_parallel_opt_out(self):
        def marker():
            return __in_psyco__

        proxies = [psyco.proxy(marker) for _ in range(9)]
        self.assertTrue(all(p() is True for p in proxies))
        barrier = threading.Barrier(8)

        def disable(proxy):
            barrier.wait(timeout=15)
            psyco.cannotcompile(proxy)
            return proxy()

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(disable, proxies[:-1]))
        self.assertTrue(all(value is False for value in results))
        self.assertIs(proxies[-1](), True)
