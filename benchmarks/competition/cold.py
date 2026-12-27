"""Fresh-process import and time-to-first-result samples, interleaved by round."""
import argparse
import json
import math
import os
from pathlib import Path
import random
import subprocess
import time

# Time only the configured import inside the process. Do not preload timeit,
# functools or JSON, which are part of the import dependency graph.
PROBE = """
from __future__ import division, print_function
import time
import sys
clock = getattr(time, 'perf_counter', time.time)
if sys.platform.startswith('java'):
    from java.lang import System
    clock = lambda: System.nanoTime() / 1e9
mode, phase = sys.argv[1:3]
start = clock()
if phase == 'stdlib':
    import json
    elapsed = clock() - start
elif phase == 'startup':
    elapsed = 0
else:
    if mode == 'psyco':
        import psyco
    elif mode == 'cinderx':
        import cinderx
        import cinderx.jit as jit
        if not cinderx.is_initialized() or not jit.is_enabled():
            raise RuntimeError('CinderX JIT unavailable')
        jit.auto()
    imported = clock() - start
    if phase == 'import':
        elapsed = imported
    else:
        if phase == 'first-fields':
            class Flags(object):
                def __init__(self):
                    self.ready = self.enabled = True
            flags = Flags()
            def work(flags):
                return flags.ready and flags.enabled
            args, expected = (flags,), True
        elif phase == 'first-triples':
            class Flags(object):
                pass
            flags = Flags()
            flags.ready, flags.waiting, flags.holding = True, True, False
            def work(flags):
                return flags.ready and flags.waiting and not flags.holding
            args, expected = (flags,), True
        elif phase == 'first-writes':
            class Flags(object):
                pass
            flags = Flags()
            def work(flags):
                flags.ready = True
                flags.enabled = False
                flags.marker = None
                return flags
            args, expected = (flags,), flags
        elif phase == 'first-xor':
            def work(a, b):
                return a ^ b
            args, expected = (9, 2), 11
        elif phase == 'first-compound':
            def work(a, b, c):
                return (a + b) / c
            args, expected = (9, 2, 4), 2.75
        elif phase == 'first-ratio':
            def work(a, b):
                return a / b
            args, expected = (9, 2), 4.5
        elif phase == 'first-division':
            def work(a, b):
                return a * 7 / b
            args, expected = (9, 4), 15.75
        elif phase == 'first-crc':
            def work(data):
                state = 0xffffffff
                for value in data:
                    state ^= value
                    bits = 8
                    while bits:
                        state = (state >> 1) ^ (0xedb88320 & -(state & 1))
                        bits -= 1
                return state ^ 0xffffffff
            data = b'123456789'
            if sys.version_info[0] == 2:
                data = bytearray(data)
            args, expected = (data,), 0xcbf43926
        else:
            def work(n):
                total = 0
                while n > 0:
                    total += n
                    n -= 1
                return total
            args, expected = (1000,), 500500
        target = psyco.proxy(work) if mode == 'psyco' else work
        if mode == 'numba':
            import numba
            target = numba.njit(work)
        result = target(*args)
        if result != expected:
            raise AssertionError(result)
        if phase == 'first-writes' and (result is not flags or
                (flags.ready, flags.enabled, flags.marker) != (True, False, None)):
            raise AssertionError('wrong stored values')
        elapsed = clock() - start
print('%.9f' % elapsed)
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--rounds', type=int, default=7)
    parser.add_argument('--cpu', type=int, required=True)
    parser.add_argument('--timeout', type=float, default=25)
    parser.add_argument('--frontend-only', action='store_true',
                        help='measure first field predicates and writes, mixed division and CRC results')
    parser.add_argument('--ratio-only', action='store_true',
                        help='measure import through the first true division of two parameters')
    parser.add_argument('--compound-only', action='store_true',
                        help='measure import through first checked (a + b) / c')
    parser.add_argument('--xor-only', action='store_true',
                        help='measure import through first checked x ^ y')
    args = parser.parse_args()
    if sum((args.ratio_only, args.frontend_only, args.compound_only, args.xor_only)) > 1:
        parser.error('select one first-result mode')
    if args.rounds < 1 or args.timeout <= 0:
        parser.error('positive rounds and timeout required')
    configs = json.loads(args.config.read_text())
    jobs = []
    for name, config in configs.items():
        mode = config.get('mode', 'plain')
        if args.xor_only:
            if mode in ('plain', 'psyco', 'cinderx', 'numba'):
                jobs.append((name, 'first-xor'))
            continue
        if args.ratio_only or args.compound_only:
            if mode in ('plain', 'psyco', 'cinderx', 'numba'):
                jobs.append((name, 'first-compound' if args.compound_only else 'first-ratio'))
            continue
        if args.frontend_only:
            if mode in ('plain', 'psyco', 'cinderx'):
                jobs.extend((name, phase) for phase in
                            ('first-fields', 'first-triples', 'first-writes', 'first-division', 'first-crc'))
            continue
        # Cython and Nuitka require separately precompiled kernels and are
        # intentionally not treated as ordinary interpreters for first result.
        phases = ['startup', 'stdlib']
        if mode not in ('cython', 'nuitka'):
            phases.append('first')
        if mode in ('psyco', 'cinderx'):
            phases.append('import')
        jobs.extend((name, phase) for phase in phases)
    with args.output.open('x') as ledger:
        for round_index in range(args.rounds):
            random.Random(20261226 + round_index).shuffle(jobs)
            for name, phase in jobs:
                config = configs[name]
                env = dict(os.environ, PYTHONHASHSEED='1', PYTHONDONTWRITEBYTECODE='1',
                           PYTHON_JIT=str(config.get('jit', 0)), OMP_NUM_THREADS='1',
                           OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', NUMBA_NUM_THREADS='1')
                env.pop('PYTHONPATH', None)
                if config.get('pythonpath'):
                    env['PYTHONPATH'] = config['pythonpath']
                command = ['taskset', '-c', str(args.cpu), *config['command']]
                command += (['-c', 'print(42)'] if phase == 'startup' else
                            ['-c', PROBE, config.get('mode', 'plain'), phase])
                start = time.perf_counter()
                row = dict(engine=name, phase=phase, round=round_index + 1)
                try:
                    result = subprocess.run(command, env=env, capture_output=True,
                                            timeout=args.timeout, text=True)
                    row.update(wall_seconds=time.perf_counter()-start, rc=result.returncode)
                    if result.returncode == 0:
                        value = float(result.stdout.strip())
                        if not math.isfinite(value) or value < 0 or (phase == 'startup' and value != 42):
                            raise ValueError('bad probe result')
                        if phase != 'startup':
                            row['internal_seconds'] = value
                    else:
                        row['error'] = result.stderr[-1500:]
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    row['error'] = str(exc)
                ledger.write(json.dumps(row) + '\n')
                ledger.flush()


if __name__ == '__main__':
    main()
