# Cold lowering for constant field stores

Linux x86-64, 27 December 2026. Source `2b4baca64c2daa8e984c92b21338dfce3e3d834b`, previous candidate
`982b85c4be8482ac475f683e08482ba0405fdd54`, integrated `devel` `4d42329c7fca30d2252cf942de7f4f01f4123214`.

Canonical CPython 3.15 bytecode for consecutive receiver attribute stores
of `True`, `False` or `None` produces the existing native write plan
without loading `dis`. The fast path validates the receiver, constants,
name indices, cache words and return. Source order, repeated stores, and the
return of the receiver or `None` are preserved. Other shapes retain the
existing decoder.

The previous candidate failed the new lazy-import assertion. Six clean installs
passed 371 test entries,
1,474,560 numerical outcomes,
555,264 signed divisor
outcomes and 10,800 keyword
binding outcomes. A [deterministic write oracle](../field_write_oracle.py) also
matched 1,728 cases in each build, including
repeated stores, both return shapes and custom attribute setters.

| Workload | Candidate | Previous | Median paired speedup | Faster rounds |
| --- | ---: | ---: | ---: | ---: |
| Cold write lowering, return receiver | 13.911 µs | 1025.766 µs | 73.651× | 25/25 |
| Cold write lowering, return None | 13.210 µs | 995.920 µs | 80.026× | 25/25 |
| First field update, screening | 3.706 ms | 4.586 ms | 1.184× | 15/17 |
| First field update, confirmation | 3.749 ms | 4.645 ms | 1.272× | 23/25 |
| First field read, control | 3.716 ms | 4.109 ms | 1.035× | 14/25 |
| First division result, control | 4.792 ms | 5.113 ms | 1.024× | 16/25 |
| First CRC result, control | 5.336 ms | 5.352 ms | 0.987× | 12/25 |
| Richards, warmed | 23.461 ms | 23.428 ms | 0.973× | 3/7 |
| Richards, warmed (without PGO) | 25.841 ms | 24.051 ms | 0.964× | 2/7 |
| Richards, extended warmup | 19.455 ms | 20.074 ms | 1.023× | 4/7 |
| Richards, extended warmup (without PGO) | 21.787 ms | 23.979 ms | 1.078× | 6/7 |
| Richards, compared with prior PGO binary and new fields | 19.455 ms | 19.757 ms | 0.998× | 3/7 |
| Keyword dispatch, extended warmup | 251.326 ns | 255.453 ns | 1.014× | 4/7 |
| Object operations, warmed | 189.042 µs | 195.145 µs | 1.011× | 4/7 |
| Mixed signed division | 54.330 ns | 53.794 ns | 0.969× | 3/7 |
| Fresh process | 13.275 ms | 14.017 ms | 0.993× | 4/9 |
| Psyco import | 0.393 ms | 0.432 ms | 1.100× | 5/9 |

Both direct write shapes returned the exact expected plans in 200 fresh workers.
The previous build loaded `dis` in every worker. The candidate completed all
of its trials with `dis` still unloaded. These direct durations cover lowering
after the imports. First-result durations include import and activation.
Table rows use PGO variants unless marked otherwise.
The first-update gain after subtracting the paired division control was
standard +0.556 ms (15/25 positive) and PGO +1.153 ms (18/25 positive). First-result and warm throughput remain separate
from direct lowering. Ratios are medians of paired samples.
The extended warmup includes the candidate field module installed with the
previous build's PGO extension. The standard native text was byte-identical
across builds. The separately trained PGO native text differed.
The Richards series used different warmup budgets. The small slowdown with
short warmup did not persist with extended warmup. The seven-round follow-up
varied by build and does not establish a release-worthy Richards result.

The latest candidate ran 30 of 97
pyperformance entries. Versioned history covers 86.
The suite uses fixed-loop workers. The common matrix includes ordinary CPython,
CPython JIT, PyPy, CinderX, Jython, GraalPy and Numba. The first common Cython and
Nuitka workers lacked their compiled fixtures. Both were rerun separately with
the verified fixtures and interleaved CPython and Psyco controls.
Jython 2.7.5 uses the same applicable workload semantics
with explicit true division. The queue probe verified every payload in
the same two-producer workload on both Python 2.7 and Python 3.
The dedicated queue runs report whole batches after eight warmup batches.
Specialized compilers were not benchmarked in this thread workload.
Python 3-specific cases are unsupported on Jython.
GraalPy 25.6.5 CE Native is a separate Python 3 runtime. Cinex could not be
identified. Jython 2.7.5 3814.7 ms cold process median, 199.2 MiB warmed peak RSS median. GraalPy 25.6.5 CE Native 101.1 ms cold process median, 309.1 MiB warmed peak RSS median.
[Prior JVM cold-memory samples](2026-12-27-b2034dc-cold-jvm-rss.csv) are retained.
Individual allocation counts, AArch64 and free-threaded performance were unmeasured.

PR #32 remains open. The exact trial merge passed x86-64 tests at an earlier checkpoint. AArch64 verification and independent review remain pending. This
candidate is branch-only and no PyPI release was issued.

- [Common workload matrix](2026-12-27-2b4baca-common.csv) and [geomeans and process metrics](2026-12-27-2b4baca-common.json)
- [Cython and Nuitka matched rerun](2026-12-27-2b4baca-compiler-recovery.csv) and [rerun geomeans and process metrics](2026-12-27-2b4baca-compiler-recovery.json)
- [Threaded queue comparison](2026-12-27-2b4baca-thread.csv), [process metrics](2026-12-27-2b4baca-thread.json) and [queue probe](../thread_queue.py)
- [Repeated matched grid](2026-12-27-2b4baca-matched.csv), [paired ratios for each comparator](2026-12-27-2b4baca-paired.csv) and [batch tails](2026-12-27-2b4baca-batch-tail.csv)
- [Extended warmup confirmation](2026-12-27-2b4baca-warm-confirm.csv)
- [Startup and import](2026-12-27-2b4baca-cold.csv) and [separate JVM cold measurements](2026-12-27-2b4baca-cold-jvm.csv)
- [First-result screening](2026-12-27-2b4baca-front.csv), [JVM first-result comparison](2026-12-27-2b4baca-front-jvm.csv) and [25-round confirmation](2026-12-27-2b4baca-front-confirm.csv)
- [Direct field lowering](2026-12-27-2b4baca-direct.csv) with the [probe](../field_lowering.py)
- [Individual pyperformance results](2026-12-27-2b4baca-suite.csv) and [coverage with measurement ages](2026-12-27-2b4baca-coverage.csv)
- [Source, flags, versions, raw records and correctness](2026-12-27-2b4baca-metadata.json)
