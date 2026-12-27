"""Run with the competition directory on PYTHONPATH. Report ns per lookup."""
import json
import os
from pathlib import Path
import sys
import time


def worker():
    import psyco

    class Receiver:
        def ratio(self, n, *, divisor):
            return n / divisor

    receiver = Receiver()
    method = psyco.proxy(receiver.ratio)
    func = method.__func__
    get = psyco.unproxy
    assert get(func) is Receiver.ratio
    assert get(method).__self__ is receiver and get(method).__func__ is Receiver.ratio
    assert method(-7, divisor=2.0) == get(method)(-7, divisor=2.0) == -3.5
    result = {}
    for name, obj in (("function", func), ("method", method)):
        for i in range(10000):
            get(obj)
        samples = []
        for _ in range(7):
            start = time.perf_counter_ns()
            for i in range(30000):
                get(obj)
            samples.append((time.perf_counter_ns() - start) / 30000)
        result[name] = samples
    print(json.dumps(result))


def main(config, output, cpu):
    from run import execute, install_shutdown_handler
    install_shutdown_handler()
    engines = json.loads(Path(config).read_text())
    names = list(engines)
    with Path(output).open("x") as stream:
        for trial in range(24):
            shift = trial % len(names)
            order = names[shift:] + names[:shift]
            if trial // len(names) % 2:
                order.reverse()
            for engine in order:
                env = dict(os.environ, PYTHONPATH=engines[engine], PYTHONHASHSEED="1", PYTHON_JIT="0")
                row = execute([sys.executable, "-S", str(Path(__file__).resolve()), "--worker"],
                              env, Path(output).resolve().parent, int(cpu), 8)
                if row["rc"]:
                    raise RuntimeError((engine, row["stderr"]))
                row.update(engine=engine, round=trial+1, samples_ns=json.loads(row.pop("stdout")))
                row.pop("stderr", None)
                stream.write(json.dumps(row)+"\n")
                stream.flush()


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    else:
        main(*sys.argv[1:])
