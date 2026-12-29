# Psyco 3

Psyco specializes selected Python functions to native machine code at runtime.
This alpha supports **CPython 3.10 through 3.15 on Linux**. It has no runtime
dependencies outside the Python standard library.

## Installation

The distribution is named `psyco3` and the Python import is `psyco`. Once the
alpha is published on PyPI, install it with:

```sh
python -m pip install --pre psyco3
```

To install directly from a checkout:

```sh
python -m pip install .
```

To install from a distribution file, pass its path to `python -m pip install`.
A compatible wheel includes the compiled extension. Building from source
requires the matching CPython development headers and a GNU C11 compiler with
GCC-style assembler and integer-overflow builtins.

On standard CPython 3.15, native GCC builds for x86-64 and AArch64 use
profile-guided optimization. The build runs the correctness suite and a small
tree traversal, instruction interpreter and byte reductions at several vector
widths on an instrumented copy of the extension, then builds the
wheel with the collected profile. Set `PSYCO_PGO=0` for a single-pass build
or `PSYCO_PGO=1` to require the profiled build on these targets.

The Linux backends target 32-bit x86 (i686), x86-64, little-endian AArch64,
ARMv6, ARMv7, SPARC32plus, SPARC64, MIPS o32 and MIPS64 n64. Both MIPS
ABIs support little-endian (`mipsel`, `mips64el`) and big-endian (`mips`,
`mips64`) systems. On MIPS, install the source distribution with
`python -m pip install --no-binary=psyco3 --pre psyco3` after publication,
or pass the local source archive to pip. The compiler uses the ABI and byte
order of the running CPython. On x86, a 32-bit CPython uses the i686 wheel
even on a 64-bit kernel.

Use the `mipsel` wheel directory for 32-bit little-endian o32 and
`mips64el` for 64-bit little-endian n64. Keep these wheels separate from
big-endian builds because the generic Linux wheel tags omit MIPS byte order. Free-threaded CPython
3.13–3.15 uses a separate wheel for each minor release (for example,
`cp315-cp315t`). With the matching directory supplied to `--find-links`,
pip selects the ABI for the running interpreter automatically.

## Use

```python
import psyco

def total(n):
    result = 0
    while n > 0:
        result += n
        n -= 1
    return result

fast_total = psyco.proxy(total)
assert fast_total(100) == 5050
```

`psyco.proxy(f)` creates a specialized callable. `psyco.bind(f)` enables
specialization for existing references to a function. `psyco.full()` enables
automatic selection. `psyco.profile(threshold=8)` normally waits for repeated
calls. On standard CPython 3.15 it can select grouped rows and filtered byte
buffers on their first large input. A matching grouping loop over a row
iterator such as `csv.reader` can also enter on its first call on this backend.

For a one-shot analysis, use `psyco.profile(module=__name__)` before loading
the data. Only functions defined in that module participate in automatic
selection. Imported helpers still run normally. Use `module=globals()` for
an isolated execution namespace, or pass a loaded module object. The same
option is available on `psyco.full()`. Changing the scope takes effect on
subsequent calls. Explicit bindings and proxies stay active across scopes.
On the public call adapter, define filtered-byte or grouped-row functions
before enabling a module scope to select those recognized templates on
their first invocation. Other functions discovered by the profiler can
specialize on subsequent calls. Use `psyco.proxy(f)` for explicit selection.

`psyco._psyco.native_stats()` reports native compilations and calls.

Psyco handles selected integer operations, comparisons, branches, loops and
straight-line floating-point arithmetic. A loop that adds or subtracts each
item of an exact tuple of integers can run in a checked native loop when the
accumulator starts at an integer literal. Other bytecode, unsupported operand
types and integer overflow fall back to CPython. On regular CPython 3.15,
Psyco hooks the frame evaluator. Repeated positional calls can enter numeric
programs directly. On x86-64 and AArch64, short unary arithmetic expressions
keep intermediate integers or doubles in registers. It specializes reads of plain instance fields,
short-circuit boolean field expressions, simple flag assignments and indexed
lookups in lists or tuples held by a global object's field. For methods that
combine calls, field updates, integer arithmetic, indexing and branches, the
object backend compiles a direct-threaded program of native C operations.
It caches ordinary fields and methods by type and fuses common operations,
including calls to simple field methods and loops that follow object links.
On a guard miss CPython resumes at the original bytecode position, with earlier
side effects preserved. A method lookup followed by a return to CPython is
counted separately from a completed call. On earlier supported versions and on
free-threaded builds it uses a function-call adapter. Automatic discovery in
the adapter sees module-level functions on the thread that enabled profiling.
Recursive specialization depth, compact object layouts and historical
profiler tuning options are unavailable in this port.

The portable adapter uses vectorcall and a per-function keyword index for
complete calls with up to 16 parameters. Larger signatures and omitted
arguments retain general binding. Defaults are read at call time. On
free-threaded CPython 3.13, synchronize changes to `__defaults__` and
`__kwdefaults__` with all calls using the same lock, or update defaults
before starting worker threads. Replacing defaults during concurrent calls
can crash even an unwrapped Python function on 3.13t.

On standard CPython 3.15, eligible callers can inline a no-argument method that
returns two to four fields and unpack its result directly. For example,
`x, y = point.coords()` can read the fields of `return self.x, self.y`
without creating a tuple. This supports ordinary instance fields and Python
`__slots__`, with checks for the receiver type, shadowed methods and changes
to the method or descriptors. Returning the tuple to other code retains its
ordinary Python behavior. A caller such as `return rect.area() * scale` can
also inline `return self.width * self.height`. Both operations may add,
subtract or multiply, with a positional argument or literal on the right in
the caller. Two exact compact integers or two exact floats can stay unboxed
across the call. The integer path checks for overflow and the floating-point
path rounds each operation separately. Automatic selection skips functions
with cell or free variables before invoking the compiler. Straightforward
field reads and two-field arithmetic can run without importing `dis`.

Adjacent object arithmetic operations such as
`total + (x * y)` can keep the intermediate product unboxed for exact compact
integers or floats. Automatic selection periodically retries unsuccessful plans
when later inputs may fit, including calls from another object plan. Explicit
bindings remain eager. An object loop over an exact list or tuple uses
CPython's virtual iterator. A branch that builds a dictionary or formats a
value can resume in CPython even after earlier iterations updated an object.

For the four-argument loop below, the native path checks the exact tuple,
integer indices and scale at entry. It validates the entire index interval
once, including negative indices and intervals crossing zero. For exact
integers it sums the items and multiplies once at the end. With an exact
float scale it preserves the order and rounding of each multiply and add.
The same reduction supports `for item in values: total += item * scale` on an
exact tuple. The byte-buffer path continues to handle bytes and memoryviews.

```python
def scaled_sum(values, i, stop, scale):
    total = 0
    while i < stop:
        total += values[i] * scale
        i += 1
    return total
```

On standard CPython 3.15, sums of field products such as
`a.x * b.x + a.y * b.y` can keep the products unboxed. The evaluator checks
the two receiver layouts once for the expression and checks each field value.
It can also keep exact float arithmetic and comparisons in an object loop
with ordinary Python fallback for customized operators or descriptors.

Straight-line expressions such as `x * 7 - 1` can keep both an integer
and a float variant. The float variant accepts exact floats and promotes
integer literals only when every arithmetic operation has a float operand
and the literals are exactly representable within the 53-bit limit.

## Row aggregation and filtered byte buffers

The following two loop bodies can enter native code through `psyco.proxy`.
The compiler checks their complete bytecode on the running CPython version.

```python
def group_rows(rows, wanted):
    totals = {}
    for category, status, amount in rows:
        if status == wanted:
            totals[category] = totals.get(category, 0) + int(amount)
    return totals


def filter_bytes(data, minimum, scale):
    total = 0
    for b in data:
        if b >= minimum:
            total += b * scale
    return total
```

Grouping accepts materialized lists and tuples on GIL builds. On standard
CPython 3.15, `psyco.full()` or `psyco.proxy(group_rows)` can also process a
`csv.reader` directly. The loop keeps a running dictionary and the current
row's local variables. Short ASCII amounts can contain a sign, surrounding
whitespace and underscores between digits. Fresh, unshared CSV row lists
transfer ownership of their three string fields to the frame locals. If a
value needs ordinary Python conversion, or an iterator callback requests
the caller's frame, CPython continues with the
same iterator and running totals. On the public-API adapter, streaming uses
Python. GIL builds of that adapter can specialize batches under 65,536 rows.

For byte reductions, the compiler recognizes the iteration, up to two
predicates, and addition or subtraction from a zero seed. Predicates can
compare or test a masked byte. The update can sum selected values or count
matches with a constant or argument as the increment. Bounds, masks and
scales can be integer arguments or literals. For example, both `if low <= b < high:` and
`if b >= low and b < high:` can guard `total -= (b & mask) * scale`.
The native path accepts exact bytes and contiguous unsigned-byte views,
checks the operands once per call, and accumulates in bounded chunks. The
unfiltered sum uses the existing CPU-dispatched kernel. Unsupported types
and layouts use Python. On the public-API adapter, filtered and weighted
zero-seed loops over exact immutable bytes or contiguous unsigned-byte views
of those bytes can process inputs of 4 MiB or more. They combine
1 MiB native results as Python integers, checking monitoring between batches.
A native chunk that overflows can replay the pure loop in Python. On
standard CPython 3.15, profiled selection can try a short loop on its first large byte buffer (4,096 bytes) or materialized input
(128 rows). Use `psyco.proxy` to select explicitly on all supported versions.

On the 3.15 frame backend, an arithmetic operation over two inline instance
fields (`p.x * p.y`, for example) can consume both numbers while their owner
is live. The cached type, storage and exact numeric operands are checked
before using borrowed references. Descriptors and overloaded operators follow
ordinary Python lookup and ownership rules.

Run `python benchmarks/data_loops.py 100000 9` for fresh-process timing and
peak resident memory, including materialized rows, batches and streaming.
Add `--formatted` for signed decimal fields with whitespace and separators.
Run `benchmarks/loop_variants.py --engine python` and again with
`--engine proxy` to compare twenty byte loops. Each result includes a
CPython result check, the number of timed calls with native completions,
and the number of completions (which can include multiple chunks per call).
Use `--engine full` for automatic selection or `--case NAME` to isolate a loop.
Use `--engine cinderx` to time the same functions after CinderX confirms
explicit compilation.

## Runtime CPU dispatch

For an exact `bytes` object, Psyco specializes loops of the form
`for value in data: total += value` or `total += value.bit_count()`. Both
also support subtraction and an integer literal as the initial accumulator.
Short inputs and the final partial vector use bounded loads. Integer overflow,
custom iterators and overridden methods retain ordinary Python behavior.

| Target | Byte sum | Byte population count |
| --- | --- | --- |
| i686 and x86-64 | SSE2, AVX2, AVX-512F + BW | POPCNT, AVX2, AVX-512F + VPOPCNTDQ |
| AArch64 | Advanced SIMD (NEON), SVE | Advanced SIMD (NEON), SVE, SVE2 |
| Other supported Linux targets | Baseline | Baseline |

The extension selects kernels using x86 CPUID and the OS-enabled register
state in XCR0, or Linux hardware capabilities on AArch64. The same wheel runs
on older CPUs of its ABI. Standard CPython 3.15 also sums tuples of cached
small integers using AVX2, AVX-512F or AArch64 NEON. Other tuple entries use
the existing checked path.

`psyco.cpu_features(4096)` reports the usable features relevant to these
operations and the kernels selected for that many bytes or tuple elements.
To benchmark narrower implementations, set `PSYCO_SIMD_MAX_BITS` to
`0`, `128`, `256` or `512` before starting Python. The ceiling applies
to explicitly dispatched vectors. Baseline compiler instructions and scalar
POPCNT remain available. An explicit ceiling selects fixed-width kernels on
AArch64, since a thread's SVE vector length can change. Leave the variable
unset for automatic dispatch. Run `python benchmarks/simd.py` to compare
input sizes and record the selected kernels and timings.

The byte kernels also handle unsigned, one-dimensional contiguous memoryviews
over `bytes`, including misaligned slices. GIL builds additionally handle
views over `bytearray`. A loop of the form `for b in view: total ^= b` uses
SSE2, AVX2, AVX-512F, NEON or SVE when available. Strided views, other
formats and mutable backing on free-threaded Python retain Python iteration.

For loops that add or subtract `b * b` for each unsigned byte, Psyco can
compute a sum of squares over the same buffers. On x86 it selects AVX2 for
chunks of at least 128 bytes. From 512 bytes it can use the 512-bit
unsigned-byte dot product `VPDPBUUD` with AVX10.2 (or AVX10.1 with
`AVX10_V1_AUX`) and OS-enabled ZMM state. AArch64 can use SVE for the
same operation. Other targets use a portable kernel.
`psyco.cpu_features(n)["byte_sum_squares"]` reports the selection
for a chunk of length `n`. Use `python benchmarks/simd.py --group squares`
and `PSYCO_SIMD_MAX_BITS` to compare widths on the same inputs.

Psyco also recognizes the two bit-at-a-time checksum loops in
`benchmarks/simd.py`. They initialize and finalize with `0xffffffff`,
XOR each byte into the state, and perform eight right-shift steps using
a local countdown. The reflected polynomial selects IEEE CRC-32
(`0xedb88320`) or CRC-32C/Castagnoli (`0x82f63b78`). On x86, IEEE CRC-32
uses PCLMULQDQ folding from 128 bytes. CRC-32C uses SSE4.2 CRC32 and
can switch to PCLMULQDQ from 512 bytes.
AArch64 can use its scalar CRC extension for both. Otherwise the generated
plan uses a portable table. The compiler verifies the complete loop before
substituting a kernel. `psyco.cpu_features(n)` reports `crc32` and `crc32c`.
Run `python benchmarks/simd.py --group crc` to measure the loops, or add
`--engine zlib` for the standard library's native IEEE CRC-32 comparison.

For chunks of at least 512 bytes on AArch64, SVE2 population count uses
widening pairwise accumulation and one horizontal sum per chunk. SVE handles
byte sum of squares with unsigned dot products. Both adapt to the running
thread's vector length and use predicated loads for the final partial vector.

Integer code specializes `x.bit_count()`, `x.bit_length()`, the masks
`x & (x - 1)` and `x & -x`, and variable left and right shifts. On x86-64
the compiler can emit POPCNT, LZCNT, BMI1 BLSR/BLSI and BMI2 SHLX/SARX
independently. On AArch64 it uses CLZ and, where available, NEON CNT for
population count. Signed word overflow, negative or oversized shift counts,
large Python integers and custom methods can return to CPython.
Run `python benchmarks/simd.py --group bitops` to time these workloads.
For a same-wheel comparison, set `PSYCO_DISABLE_WORD_ISA=1` before starting
Python to use the baseline scalar instructions. Byte-kernel selection remains
controlled by `PSYCO_SIMD_MAX_BITS`.

On x86-64, the CPython 3.15 GIL backend uses six integer temporaries for
straight-line expressions in one argument. With Intel APX and OS-enabled
extended register state it can use up to 16, enough for the current limit
of 32 instructions per scalar expression. This keeps deeper additions,
subtractions and multiplications in registers. Where the CPU also advertises
APX NDD, `x + constant`, `x - constant`, `x * constant` and their `x op x`
forms can write directly to a distinct result register. Each arithmetic
operation still checks signed overflow before continuing.
`psyco.cpu_features()` reports the active limit in `scalar_int_registers`
(zero on backends without scalar leaves), and `scalar_int_ndd` reports
whether three-operand emission is enabled. `PSYCO_DISABLE_WORD_ISA=1`
also selects the ordinary x86-64 integer path.
Run `python benchmarks/simd.py --group scalar` to time a simple addition
and two nested integer expressions on the host CPU.

## Building distributions

From a clean checkout with a supported Linux interpreter:

```sh
python -m pip install build twine auditwheel patchelf
python -m build
auditwheel repair --wheel-dir wheelhouse dist/*.whl
python -m twine check --strict dist/*.tar.gz wheelhouse/*.whl
```

The build creates a source archive and then compiles a wheel from that archive.
For a release, use the source archive and the repaired wheels in `wheelhouse/`.
Each wheel is specific to a CPython ABI and architecture. Build additional
wheels from the same source archive on the desired targets. To test an
installed distribution, run `python tests/test_port.py` from the checkout
with the interpreter that installed it.

GitHub Actions checks the source distribution and builds and tests manylinux
wheels for x86-64 and AArch64. Other supported Linux architectures can build
from the source distribution. The `publish-pypi.yml` workflow publishes only
from matching `v<version>` tags pushed to this repository, using PyPI Trusted
Publishing and the `pypi` environment. Pull requests and manual checks build
artifacts without uploading to PyPI.

To inspect Richards coverage on standard CPython 3.15, install Psyco and
`pyperformance==1.14.0` and run
`python benchmarks/compare_cinderx.py --coverage coverage.csv`. The CSV compares
ordinary Python call counts with completed and partial Psyco calls per function.

To measure automatic selection, install `pyperformance==1.14.0` and run
`python benchmarks/automatic.py --cpu 2` with a CPU in your affinity mask.
Use `--engine python psyco scoped` to compare ordinary CPython, unrestricted
`psyco.full()` and `psyco.profile()` restricted to each benchmark module.
The default selection covers 25 workloads. Each runs with CPython and
with `psyco.full()` in separate pinned processes. JSON lines contain the raw
worker samples. Use `--engine python psyco cinderx` with CinderX installed to
include its automatic JIT on the same workloads. On standard CPython 3.15,
a separate `--diagnostics --engine psyco` run counts compilation attempts,
compilation wall time, completed calls (including inlined calls), cached
rejections, delayed retries, numeric and field guard misses, and the original
opcode at object side exits, including the operator for binary instructions. These counters cover worker warmup and samples,
including benchmark setup executed within them. Use separate runs with the
counters disabled for timings. `python benchmarks/call_overhead.py --cpu 2` also measures
startup, short scripts including an invoice calculation, warm method calls, alternating numeric types and the
scaled tuple loop. To compare revisions, supply
`--engine python old new` and set `BENCH_OLD` and `BENCH_NEW` to isolated
Psyco installation directories.

## History

The [development branch](https://github.com/proyvind/psyco/tree/devel)
incorporates the upstream revision history. The
[earlier source tree](https://github.com/proyvind/psyco/tree/c7db25b81e4cb278ab52ef9a216af33da776d084)
contains the installation instructions and sources for Python 2 and CPython
3.0–3.9. The original sources are also preserved in the
[Bitbucket archive](https://bitbucket-archive.softwareheritage.org/projects/ar/arigo/psyco.html).

## Experimental pickle acceleration

Import Psyco before taking a local reference to a pickle function:

```python
import psyco
import pickle
import cPickle                 # Python 3 alias of the same module
assert cPickle is pickle
data = pickle.dumps([[1, 2], [-1, 65536]], protocol=5)
assert pickle.loads(data) == [[1, 2], [-1, 65536]]
```

`import psyco.pickle as pickle` also works. Psyco installs the trampolines
in the already loaded stdlib module or on its first normal source import.
It leaves other loaders alone. Functions captured with `from pickle import
dumps` before activation keep their previous references. To restore the
stdlib functions call `psyco.pickle.uninstall()`, then use
`psyco.pickle.install()` to re-enable them. Importing the `cPickle` alias after
`uninstall()` leaves the stdlib functions in place. Direct calls to `_pickle`
remain available as a reference. The alias does not provide a Python 2 runtime.

For an application that imports only `pickle`, run
`python -m psyco.pickle_startup enable` in its dedicated virtual environment
and restart Python. This opt-in adds a .pth file importing Psyco at startup.
Use `python -m psyco.pickle_startup disable` to remove it, then restart.
The normal site initialization must be enabled. Installing a wheel alone
does not shadow the standard library or change other environments.

The native paths specialize protocol 4 and 5 integer lists on GIL-enabled
CPython. The encoder accepts exact lists of 2–999 items, nested up to 16
levels below the root, with exact signed 32-bit integers, no repeated lists,
at most 256 distinct lists and one frame fitting an 8192-byte workspace.
The decoder recognizes a bounded subset of complete frames, with no global
lookups or class construction in the fast path. Everything else uses
CPython, including streams, external buffers, custom reducers, cycles,
additional options and free-threaded builds. This
preserves pickle's trust model. Never load data from an untrusted source.

On Linux x86-64 with the GIL, repeated calls can also compile two native
transfer functions for a record layout. The module learns from a byte-exact
CPython example. It accepts exact dictionaries with 2–16 compact ASCII keys
(up to 63 characters each) and byte-range unsigned integers, doubles or
booleans. A list of 2–64 records or a dictionary of 2–16 records can share
the same ordered key objects. Repeated references to a record retain their
identity. The limits are 256 scalar fields and a 4096-byte frame.
The module retains up to two layouts per interpreter. Their templates keep
the keys, with data slots cleared. Each load reconstructs fresh containers.
The generated functions only transfer scalar slots at checked offsets.
The JIT never executes input bytes. On a guard miss or if executable memory
is unavailable, the original CPython operation handles the call.

Run `python benchmarks/pickle_graph.py` with msgspec and orjson installed
for a randomized-order comparison. JSON and MessagePack expand shared
records and do not preserve aliases. The `jit_delta` counters report plans
compiled and actual dump/load hits during the timed part of each case.

Run `python tests/test_pickle_fast.py` against an installed wheel.
`benchmarks/pickle_confirm.py` compares against the original C functions
in paired trials. `benchmarks/pickle_matrix.py` emits raw JSON lines and
supports stock, psyco, pure, cinder, third, formats and array modes.
Other formats and Python 2 results require their own comparison groups.
