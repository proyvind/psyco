# Psyco3 protocol 4/5 boundary and BININT2 results, 27 December 2026

## Scope

All four stages use the same external Linux x86-64 host. Each candidate and each integrated tree received a separate PGO build and offline install on CPython 3.15.3. See meta.json for platform, package sizes, compiler versions, native text hashes and UTC ledger timestamps.

| Stage | Tested | Base | Role |
| --- | --- | --- | --- |
| a56-pre | 5efce3f68812b349831244c56b332821e906c6ae | 865b9046 | PR 56 |
| a56-post | 5311afc12b6e232abe89ad4a5cde8e25df6f4743 | 865b9046 | integrated PR 56 |
| a56-final | 4a6d09da870da6cb8020694ed8612074310f2fa6 | 5311afc1 | refreshed PR 55 |
| a56-clean | 21b5d2d382ccbf86a79a1d26d39bb5538e1bd6cb | 5311afc1 | integrated PR 55 |

The previous integrated build in the broader comparisons is af6ce6e2 for pre and 865b9046 for clean. The published package is 1.7.0a7. It lacks the native pickle API and uses the stock path in the serialization screen.

## Correctness

The outer list terminator could fill an 8192-byte buffer and leave no byte for STOP. UBSan caught the final store in 865b9046. Both integrations passed the same test with UBSan and matched CPython for 3084 generated streams of sizes 8064 through 8320. The native writer now yields the entire call to the original pickler when STOP cannot fit.

The clean integrated install passed 29 codec tests, 74 port tests, 245760 mixed arithmetic comparisons, 131584 BININT2 comparisons and 37262 additional edge checks. CPython's pickle suite ran 1310 cases including 60 skips. Eight codec builds used matching existing core binaries on 3.10 to 3.15, including 3.14t and 3.15t. The graph specialization requires GIL-enabled Linux x86-64. Mismatched field widths, unsupported graphs, hooks and buffers can take the standard library path. Checks include key freshness across loads, aliases, malformed streams, protocol 5 buffers, hooks and reversible imports. Only trusted input should be unpickled. Coverage does not establish complete compatibility.

## Findings

The word workload is a four-field record containing 513, 2.25, True and 65535. In 606 paired protocol 5 observations on CPU 5, integrated PR 55 beat CPython 3.15.3 _pickle in 604 dumps and 590 loads. Median paired CPU speedups were 5.489 and 2.554. Respective speedups against integrated PR 56 were 6.238 and 2.779. Separate public API checks on CPU 3 won 60 of 61 wall-clock pairs for each operation. These are warmed results. With 16 rotating layouts the respective training speedups were only 0.581 and 0.544, rising to 3.701 and 2.832 in warmed rotation.

The eight pickle microcases gave geometric mean CPU speedups of 1.268 for dumps and 1.138 for loads versus PR 56. Dense boolean dumps slowed by about 2.6%. Loads of an ordinary small record still trail msgspec MessagePack, with a speedup of 0.958. That format is tracked separately. Richards, richards_super and first result showed no convincing gain against PR 56. Stock CPython remains faster at first result. No overall winner is inferred.

Two isolated experiments followed the clean installation. The boolean-first branch improved dense boolean dumps by 1.034 but lost ground on integer fields and repeated rows. Using PyDict_New for at most five fields gave 0.977 on small record loads. Both patches remain experimental. Their results use separate matched GCC -O3 control builds, with 303 pairs each, excluded from the integrated totals.

## Reading and replay

Run python3 replay.py with CPython 3.12 to regenerate and byte-check all three compressed tables. Raw gzip archives map relative ledger names to normalized texts. Drivers and experimental patches are in drivers.json.gz. Adjust /opt/experiment and /opt/runtimes to matching installations. Use the benchmark harness in this history branch, PYTHON_JIT=0 unless specified and PSYCO_PGO=1 for the primary builds. The paired driver disables GC, warms each callable 128 times and reverses randomized order within each round. The warmed matrix records GC state and runs each runtime in a separate process on CPU 7, with 24 warmup batches and 21 measured batches. It is a sequential screen across runtimes. Jython 2.7.5 uses protocol 2 only. Its JVM flags are in runmeta, JVM build in meta.json, and cold launches in cold-runtime.jsonl. GraalPy is the Oracle Native distribution. Python 3 compatibility cannot be inferred from Jython. Compiler adapters may delegate to their runtime. Reused artifact build durations are unavailable. No separate runnable Cinex was identified.

Speedup is reference time divided by tested time. The timing table uses ratios of medians, while the paired table uses medians of within-round ratios. Ranks apply only within each measured group. Sign tests are unadjusted and repeated samples share hosts and processes. Ignore tiny differences under variable host load. The fixed-loop pyperformance screen selects one task per workload. Coverage and age are in coverage.csv. An initial port conflict in pre was rerun with all three engines. The clean run schedules both port users sequentially. Initial failed observations are retained in exceptions.csv outside the scores. Post checks resumed with missing rounds only.

A third experiment copied exact function attribute dictionaries before setting __wrapped__. Attribute subclasses retained the original update path. The test asserted call and return events and independent metadata and reran 74 port tests and 245760 arithmetic comparisons. Median CPU speedups for empty, bound, populated and subclass metadata were 0.983, 0.992, 1.015 and 0.991. The experiment remains separate from the integrated code. The earlier __name__ trial was left untouched.

## Full-suite screens

Each screen includes all 97 installed pyperformance workloads for three engines. Nine have five rounds and the remaining 88 have two. Each engine ran on the same CPU as its comparators for the workload. Parallel partitions and shared host load limit precision. These screens do not support broad performance claims.

| Stage | Reference | Workloads | Geometric mean of median wall time ratios | Faster medians |
| --- | --- | --- | --- | --- |
| pre | base | 97 | 0.9885 | 50 |
| pre | CPython | 97 | 0.9229 | 29 |
| clean | base | 97 | 1.0413 | 52 |
| clean | CPython | 97 | 0.9431 | 33 |
