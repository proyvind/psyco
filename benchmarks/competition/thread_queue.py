"""Run a Python 2.7/3-compatible threaded queue with verified payloads."""
import argparse
import json
import os
from pathlib import Path
import random
import sys

from run import execute, install_shutdown_handler


PROBE = """
from __future__ import print_function
import json
import sys
import threading
import time
try:
    from queue import Queue
except ImportError:
    from Queue import Queue

clock = getattr(time, 'perf_counter', time.time)
if sys.platform.startswith('java'):
    from java.lang import System
    clock = lambda: System.nanoTime() / 1e9

def producer(queue, start):
    for offset in range(512):
        queue.put(start + offset)

mode = sys.argv[1]
started = clock()
if mode == 'psyco':
    import psyco
    producer = psyco.proxy(producer)
elif mode == 'cinderx':
    import cinderx
    import cinderx.jit as jit
    if not cinderx.is_initialized() or not jit.is_enabled():
        raise RuntimeError('CinderX JIT unavailable')
    jit.auto()

expected = list(range(1024))

def batch():
    queue = Queue(64)
    workers = [threading.Thread(target=producer, args=(queue, start)) for start in (0, 512)]
    for worker in workers:
        worker.daemon = True
        worker.start()
    received = [queue.get(timeout=3) for item in range(1024)]
    for worker in workers:
        worker.join()
    if sorted(received) != expected:
        raise AssertionError('queue lost or duplicated values')

batch()
first = clock() - started
warm_store = clock()
for iteration in range(8):
    batch()
warm = clock() - warm_store
samples = []
for iteration in range(7):
    start = clock()
    batch()
    samples.append(clock() - start)
print(json.dumps({'result': [1024, 523776], 'first_seconds': first,
                  'warmup_seconds': warm, 'samples_seconds': samples,
                  'version': sys.version, 'warmup_batches': 8}))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpu", required=True, type=int)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=20, help="seconds per interpreter process")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    configs = json.loads(args.config.read_text())
    with args.output.open("x") as stream:
        for trial in range(1, args.rounds + 1):
            order = list(configs)
            random.Random(20261227 + trial).shuffle(order)
            for name in order:
                cfg = configs[name]
                env = dict(os.environ, PYTHONHASHSEED="1", PYTHON_JIT=str(cfg.get("jit", 0)),
                           PYTHONDONTWRITEBYTECODE="1")
                env.pop("PYTHONPATH", None)
                if cfg.get("pythonpath"):
                    env["PYTHONPATH"] = cfg["pythonpath"]
                command = [*cfg["command"], "-c", PROBE, cfg["mode"]]
                result = execute(command, env, args.output.resolve().parent, args.cpu, args.timeout)
                row = {key: result[key] for key in ("rc", "wall_seconds", "sampled_peak_rss_kib",
                       "timed_out", "user_cpu_seconds", "system_cpu_seconds")}
                row.update(engine=name, round=trial)
                if result["rc"] == 0:
                    value = json.loads(result["stdout"])
                    if value["result"] != [1024, 523776]:
                        raise ValueError("incorrect queue payload")
                    row["results"] = {"data": {"threaded-queue": value}, "version": value["version"]}
                else:
                    row["error"] = result["stderr"]
                stream.write(json.dumps(row) + "\n")
                stream.flush()


if __name__ == "__main__":
    install_shutdown_handler()
    main()
