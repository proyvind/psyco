import asyncio
import sys
import unittest

import psyco


def suspended():
    try:
        value = yield 1
        yield value
    except LookupError:
        yield -1


async def paused(value):
    await asyncio.sleep(0)
    return value


async def records(events):
    try:
        value = yield await paused(1)
        yield await paused(value)
    finally:
        events.append("closed")


def ordinary(value):
    return value + 1


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class ResumeProfile(unittest.TestCase):
    def test_async_resume_and_cleanup(self):
        from psyco import portable_api

        async def exercise():
            events = []
            stream = records(events)
            try:
                self.assertEqual(await stream.__anext__(), 1)
                self.assertEqual(await stream.asend(42), 42)
            finally:
                await stream.aclose()
            self.assertEqual(events, ["closed"])

        self.assertIsNone(sys.getprofile())
        psyco.profile(module=globals(), threshold=2)
        try:
            asyncio.run(exercise())
            self.assertEqual(ordinary(41), 42)
            self.assertIn(ordinary, portable_api._counts)
            for fn in (paused, records):
                with self.subTest(fn=fn.__name__):
                    self.assertNotIn(fn, portable_api._counts)
        finally:
            psyco.stop()
        self.assertIsNone(sys.getprofile())

    def test_resume_skips_discovery(self):
        from psyco import portable_api
        previous = sys.getprofile()
        self.assertIsNone(previous)
        psyco.profile(module=globals(), threshold=2)
        try:
            it = suspended()
            self.assertEqual(next(it), 1)
            self.assertEqual(it.send(42), 42)
            self.assertEqual(it.throw(LookupError()), -1)
            it.close()
            self.assertNotIn(suspended, portable_api._counts)
        finally:
            psyco.stop()
        self.assertIs(sys.getprofile(), previous)


def variadic(x, *args):
    return x + args[0]


def named(x, **kwargs):
    return x + kwargs["delta"]


@unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
class VariadicProfile(unittest.TestCase):
    def test_skip_unsupported_calls(self):
        from psyco import portable_api

        self.assertIsNone(sys.getprofile())
        psyco.profile(module=globals(), threshold=3)
        try:
            for _ in range(5):
                self.assertEqual(variadic(3, 0.5), 3.5)
                self.assertEqual(named(3, delta=0.5), 3.5)
            with self.assertRaises(KeyError):
                named(3)
            self.assertEqual(ordinary(2), 3)
            self.assertIn(ordinary, portable_api._counts)
            for fn in (variadic, named):
                self.assertNotIn(fn, portable_api._counts)
                self.assertNotIn(fn, portable_api._bound)
        finally:
            psyco.stop()
