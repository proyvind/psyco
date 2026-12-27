"""Run checked, identical workloads across Python implementations."""
from __future__ import print_function, division
import json
import os
import sys
import timeit
import types

sys.dont_write_bytecode = True
MODE = sys.argv[1]
if MODE not in ('plain', 'psyco', 'cinderx', 'cython', 'nuitka', 'numba'):
    raise ValueError('unknown benchmark mode: ' + MODE)
WORKSPACE = os.environ.get("PSYCO_BENCHMARK_WORKSPACE", os.path.dirname(os.path.abspath(__file__)))
if MODE in ("cython", "nuitka"):
    sys.path.insert(0, os.path.realpath(os.path.join(WORKSPACE, MODE + "-build")))
else:
    sys.path.append(WORKSPACE)
def is_compiled(module):
    # Nuitka's compiled module advertises a synthetic .py filename.
    return (getattr(module, '__compiled__', None) is not None or
            type(getattr(module, '__loader__', None)).__name__ == 'nuitka_module_loader' or
            getattr(module, '__file__', '').endswith('.so'))


import kernels
if MODE in ("cython", "nuitka") and not is_compiled(kernels):
    raise RuntimeError("compiled kernels unavailable")
CLOCK = timeit.default_timer
if os.environ.get('PSYCO_BENCHMARK_PROCESS_TIME') == '1':
    from time import process_time as CLOCK
elif sys.platform.startswith('java'):
    from java.lang import System
    CLOCK = lambda: System.nanoTime() / 1e9

WORKLOADS = [
    ('average-1000', kernels.average, (1000, 0), 250),
    ('float-literals', kernels.scale, (1.125,), 12000),
    ('float-locals', kernels.scale_local, (1.125,), 12000),
    ('small-ratio', kernels.ratio, (9, 2), 12000),
    ('wide-ratio', kernels.ratio, (2**1100, 2**1101), 5000),
    ('bitmix', kernels.bitmix, (1000, 7), 100),
    ('float-loop', kernels.float_loop, (1000, 0.5), 100),
    ('recursion', kernels.fibonacci, (13,), 80),
    ('objects', kernels.objects, (1000,), 30),
    ('collections', kernels.collections, (1000,), 40),
    ('text', kernels.text_scan, (1000,), 40),
]
if os.environ.get("PSYCO_BENCHMARK_VARYING") == "1":
    WORKLOADS.extend([
        ('float-locals-varying', kernels.scale_local, (1.125,), 4096),
        ('float-copy-varying', kernels.scale_copied, (1.125,), 4096),
        ('float-overwrite-varying', kernels.scale_overwritten, (1.125,), 4096),
        ('keyword-dispatch-varying', kernels.keyword_sum, (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12), 4096),
    ])
if os.environ.get("PSYCO_BENCHMARK_REMAINDER") == "1":
    WORKLOADS.extend([
        ('remainder-loop', kernels.remainder_loop, (1000, -7), 80),
        ('remainder-mixed-varying', kernels.remainder_mixed, (-7,), 4096),
    ])
if os.environ.get("PSYCO_BENCHMARK_NEGATIVE_DIVISOR") == "1":
    WORKLOADS.extend([
        ('negative-divisor-loop', kernels.negative_divisor_loop, (1000, -7), 80),
        ('negative-divisor-mixed-varying', kernels.negative_divisor_mixed, (-7,), 4096),
    ])
if os.environ.get("PSYCO_BENCHMARK_SQUARE") == "1":
    octets = bytearray(range(256)) * 32
    if sys.version_info[0] >= 3:
        octets = bytes(octets)
    WORKLOADS.extend([
        ('square-int-varying', kernels.square_int, (-7,), 4096),
        ('square-mixed-varying', kernels.square_mixed, (-7,), 4096),
        ('square-bytes', kernels.square_bytes, (octets,), 40),
    ])
if MODE != 'numba':
    # Only pyperf's harness import is replaced; the Richards algorithm and
    # correctness checks come from the installed pyperformance release.
    sys.modules.setdefault('pyperf', types.ModuleType('pyperf'))
    import richards_source
    if MODE in ('cython', 'nuitka') and not is_compiled(richards_source):
        raise RuntimeError('compiled Richards unavailable')
    benchmark = richards_source.Richards()
    WORKLOADS.append(('richards', benchmark.run, (1,), 1))

if MODE == 'numba':
    import numba
elif MODE == 'psyco':
    import psyco
elif MODE == 'cinderx':
    import cinderx
    import cinderx.jit as jit
    if not cinderx.is_initialized() or not jit.is_enabled():
        raise RuntimeError('CinderX JIT unavailable')
    jit.auto()

selected = os.environ.get("PSYCO_BENCHMARK_WORKLOADS")
minimum_warmup = float(os.environ.get("PSYCO_BENCHMARK_WARM_SECONDS", "0.45"))
maximum_batches = int(os.environ.get("PSYCO_BENCHMARK_WARM_BATCHES", "40"))
if minimum_warmup < 0 or maximum_batches < 4:
    raise ValueError('non-negative warmup time and at least four batches required')
results = {}
for name, original, args, repeats in WORKLOADS:
    if selected and name not in selected.split(","):
        continue
    target = original
    if MODE == 'numba':
        if name not in ('average-1000', 'float-literals', 'float-locals', 'float-locals-varying', 'float-copy-varying', 'float-overwrite-varying', 'small-ratio', 'bitmix', 'float-loop', 'keyword-dispatch-varying', 'remainder-loop', 'remainder-mixed-varying', 'negative-divisor-loop', 'negative-divisor-mixed-varying', 'square-int-varying', 'square-mixed-varying', 'square-bytes'):
            continue
        target = numba.njit(original)
    if MODE == 'psyco':
        if name == 'richards':
            psyco.profile(module=richards_source)
        else:
            target = psyco.proxy(original)
        entries = psyco._psyco.native_stats()[1]
    keywords = name == 'keyword-dispatch-varying'
    before = CLOCK()
    if keywords:
        result = target(a=1, b=2, c=3, d=4, e=5, f=6, g=7, h=8, i=9, j=10, k=11, l=12)
    else:
        result = target(*args)
    first = CLOCK() - before
    varying_float = name in ('float-locals-varying', 'float-copy-varying', 'float-overwrite-varying')
    varying = varying_float or name in ('remainder-mixed-varying', 'negative-divisor-mixed-varying', 'square-int-varying', 'square-mixed-varying')
    varying_loop = name in ('remainder-loop', 'negative-divisor-loop')
    initial = 0 if name == 'square-int-varying' else 0.0
    if varying or varying_loop:
        # Keep the call shape identical but prevent a constant-argument JIT
        # from folding all repeated calls. The checksum uses identical
        # left-to-right accumulation on Python 2.7 and 3.
        inputs = tuple(i * 73 % 4093 - 2046 for i in range(repeats))
        if varying_float:
            inputs = tuple(i / 32.0 for i in inputs)
        if varying_loop:
            expected = sum(original(args[0], sample) for sample in inputs)
        else:
            expected = initial
            for sample in inputs:
                expected += original(sample)
        if result != original(*args):
            raise AssertionError("first varying result differs")
        result = expected
    if name == 'richards' and result is not True:
        raise AssertionError('Richards scheduling invariant failed')
    if keywords:
        if result != original(*args):
            raise AssertionError('keyword call differs from positional oracle')
        inputs = tuple((i * 73 % 4093) - 2046 for i in range(repeats))
        result = sum(original(sample, *args[1:]) for sample in inputs)

    def batch():
        start = CLOCK()
        if keywords:
            value = 0
            for sample in inputs:
                value += target(a=sample, b=2, c=3, d=4, e=5, f=6, g=7, h=8, i=9, j=10, k=11, l=12)
        elif varying_loop:
            value = 0
            for sample in inputs:
                value += target(args[0], sample)
        elif varying:
            value = initial
            for sample in inputs:
                value += target(sample)
        else:
            for _ in range(repeats):
                value = target(*args)
        elapsed = CLOCK() - start
        if value != result:
            raise AssertionError((name, value, result))
        return elapsed
    warmups = []
    warmed = 0.0
    while len(warmups) < maximum_batches and (len(warmups) < 4 or warmed < minimum_warmup):
        elapsed = batch()
        warmed += elapsed
        warmups.append(elapsed / repeats)
    values = [batch() / repeats for _ in range(5)]
    if MODE == 'psyco' and name == 'richards':
        psyco.stop()
    results[name] = dict(result=result, first_seconds=first, warmup_seconds=warmups, samples_seconds=values, repeats=repeats)
    if MODE == 'psyco':
        results[name]['native_entries'] = psyco._psyco.native_stats()[1] - entries
try:
    import resource
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
except ImportError:
    peak_rss = None
if not results:
    raise ValueError('no supported workload selected')
print(json.dumps(dict(version=sys.version, mode=MODE, data=results, peak_rss_kib=peak_rss)))
