import sys
import unittest

import psyco


def suspended():
    try:
        value = yield 1
        yield value
    except LookupError:
        yield -1


class ResumeProfile(unittest.TestCase):
    @unittest.skipUnless(psyco.profile.__module__ == "psyco.portable_api", "portable only")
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
