"""Interleave signed word boundaries with compact and float subtraction."""
import json
import os
from pathlib import Path
import random
import sys
from time import perf_counter_ns

def subtract(a, b):
    return a - b

def worker(mode, trial):
    if mode == 'plain':
        fn = subtract
    else:
        import psyco
        fn = psyco.proxy(subtract)
    cases = [
        ('compact', 43, 11),
        ('minus_one', -1, 0),
        ('negative_limit', -(1 << 63), 0),
        ('positive_limit', (1 << 63) - 1, 12),
        ('positive_miss', 1 << 63, 12),
        ('negative_miss', -(1 << 63) - 1, 7),
        ('second_miss', 3, 1 << 130),
        ('huge_pair', 1 << 2048, 1 << 2048),
        ('float', 3.25, 0.5),
        ('mixed', 2.0, 1 << 62),
    ]
    random.Random(4127 + trial).shuffle(cases)
    times = {}
    for key, a, b in cases:
        expected = subtract(a, b)
        samples = []
        for i in range(7):
            start = perf_counter_ns()
            for _ in range(8192):
                result = fn(a, b)
            elapsed = perf_counter_ns() - start
            assert type(result) is type(expected) and result == expected
            samples.append(elapsed / 8192)
        times[key] = samples
    print(json.dumps(times))

def main(config, output, cpu, rounds):
    from run import execute, install_shutdown_handler
    install_shutdown_handler()
    sites = json.loads(Path(config).read_text())
    with Path(output).open('x') as dest:
        for trial in range(rounds):
            order = list(sites)
            random.Random(4127 + trial).shuffle(order)
            for e in order:
                env = dict(os.environ, PYTHONPATH=sites[e] or '', PYTHONHASHSEED='1', PYTHON_JIT='0')
                command = [sys.executable, '-S', str(Path(__file__).resolve()), '--worker',
                           'psyco' if sites[e] else 'plain', str(trial)]
                row = execute(command, env, Path(output).resolve().parent, cpu, 20)
                if row['rc'] or row['timed_out']:
                    raise RuntimeError(row)
                row.pop('stderr')
                row.update(engine=e, round=trial + 1, ns=json.loads(row.pop('stdout')))
                print(json.dumps(row), file=dest, flush=True)

if __name__ == '__main__':
    if sys.argv[1] == '--worker':
        worker(sys.argv[2], int(sys.argv[3]))
    else:
        main(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
