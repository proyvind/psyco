"""Verify outputs from the two pyperformance workers outside timing."""
import asyncio
import hashlib
import json
import shutil
from pathlib import Path
from importlib.metadata import version
import sys
import types

from pyperformance._manifest import load_manifest


class RenderProbe:
    def bench_func(self, name, render):
        assert name == "mako"
        self.result = render().encode("utf-8")


def prepare_dask(destination):
    import pyperformance

    if version("pyperformance") != "1.14.0":
        raise ValueError("loopback adapter requires pyperformance 1.14.0")
    package = Path(pyperformance.__file__).resolve().parent
    relative_script = Path("data-files/benchmarks/bm_dask/run_benchmark.py")
    source = (package / relative_script).read_text()
    scheduler = "Scheduler() as scheduler"
    worker = "Worker(scheduler.address):"
    if source.count(scheduler) != 1 or source.count(worker) != 1:
        raise ValueError("unexpected Dask workload source")
    source = source.replace(
        scheduler,
        'Scheduler(host="127.0.0.1", port=0, dashboard_address="127.0.0.1:0") as scheduler',
    ).replace(
        worker,
        'Worker(scheduler.address, host="127.0.0.1", dashboard_address="127.0.0.1:0"):',
    )
    staged_package = destination / "pyperformance"
    shutil.copytree(package, staged_package, ignore=shutil.ignore_patterns("__pycache__"))
    (staged_package / relative_script).write_text(source)


def verify_output(workload, mode):
    entry = next(b for b in load_manifest(None).benchmarks if b.name == workload)
    source = Path(entry.runscript)
    module = types.ModuleType("benchmark_worker")
    module.__file__ = str(source)
    if mode == "psyco":
        import psyco
        psyco.profile(module=module)
    elif mode == "cinderx":
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError("CinderX JIT is unavailable")
        jit.auto()
    exec(compile(source.read_bytes(), str(source), "exec"), vars(module))

    if workload == "mako":
        probe = RenderProbe()
        module.bench_mako(probe, 150, 50, 50)
        result = {"bytes": len(probe.result), "sha256": hashlib.sha256(probe.result).hexdigest()}
    else:
        original_wait = module.wait
        checked = []

        async def checked_wait(futures):
            from distributed import get_client
            done = await original_wait(futures)
            checked.extend(await get_client().gather(futures))
            return done

        module.wait = checked_wait
        asyncio.run(module.benchmark())
        assert checked == list(range(11, 111)), checked
        result = {"integers": len(checked), "first": checked[0], "last": checked[-1],
                  "sum": sum(checked)}
    print(json.dumps(result))


if __name__ == "__main__":
    workload, option = sys.argv[1:]
    if workload == "stage-dask":
        prepare_dask(Path(option))
    else:
        verify_output(workload, option)
