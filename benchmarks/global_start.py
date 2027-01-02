"""Pin one CPU and pass two installed portable Psyco site directories."""
import json
import os
import platform
import subprocess
import sys
import time


def worker(mode):
    if mode != "plain":
        import psyco

    class State:
        task = None

    globals()["state"] = State()
    exec("def schedule(): return state.task", globals())
    if mode != "plain":
        psyco.full(module=globals())
    start = time.process_time_ns()
    result = schedule()
    cost = time.process_time_ns() - start
    if mode != "plain":
        psyco.stop()
    if result is not None:
        raise RuntimeError(result)
    print(json.dumps([cost, "psyco.compiler" in sys.modules]))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        worker(sys.argv[1])
    else:
        modes = ["plain", *sys.argv[1:]]
        rows = []
        for i in range(30):
            order = modes[i % 3:] + modes[:i % 3]
            if i // 3 % 2:
                order.reverse()
            row = {}
            for mode in order:
                start = time.monotonic_ns()
                raw = subprocess.check_output(
                    [sys.executable, "-BS", __file__, mode], timeout=15,
                    env=dict(os.environ, PYTHONPATH=mode, PYTHONHASHSEED="0"))
                elapsed = time.monotonic_ns() - start
                row[mode] = json.loads(raw) + [elapsed]
            rows.append(row)
        print(json.dumps(dict(python=sys.version, platform=platform.platform(),
                              cpu=sorted(os.sched_getaffinity(0)), modes=modes,
                              columns=["first_call_cpu_ns", "compiler_loaded",
                                       "process_wall_ns"], rows=rows)))
