"""Verify ordered payloads outside the timed pyperformance concurrent_imap tasks."""
import json
import multiprocessing
from multiprocessing.pool import ThreadPool
from pathlib import Path
import sys

from pyperformance._manifest import load_manifest


def main(mode):
    script = next(Path(b.runscript) for b in load_manifest(None).benchmarks
                  if b.name == "concurrent_imap")
    sys.path.insert(0, str(script.parent))
    import run_benchmark

    if Path(run_benchmark.__file__).resolve() != script.resolve():
        raise RuntimeError("unexpected worker module")
    if mode == "psyco":
        import psyco
        psyco.profile(module=run_benchmark)
    elif mode == "cinderx":
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError("CinderX JIT is unavailable")
        jit.auto()
    elif mode != "plain":
        raise ValueError("unknown mode")

    expected = list(range(1000))
    for label, factory in (("thread", ThreadPool),
                           ("spawn", multiprocessing.get_context("spawn").Pool)):
        with factory(2) as pool:
            received = list(pool.imap(run_benchmark.f, range(1000), 10))
        if received != expected:
            raise AssertionError(label)
        print(json.dumps({"case": label, "count": len(received), "sum": sum(received)}),
              flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
