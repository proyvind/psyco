# PR 55 · Two-byte integer fields in pickle records

The reviewed candidate is f9cdbf2a79f08f4bc41dde83c01a79e4afdedc77 on 865b9046ed3d222b9fc4a2b37f15d952c9df009b. Its tree is fb8ede1aee20a7e58a4632e004dc4b29fe9f3d96. The final and clean stages measure the candidate and a separate clean installation of that exact head. Both native text sections matched on the two builds. No integrated result is claimed. Previous means af6ce6e2 and published means 1.7.0a7. The pre and ready stages are discarded designs, retained separately to show the row regressions that prompted changes.

## Findings

For protocol 5, word is a four-field record with 513, 2.25, True and 65535. The clean installation beat CPython 3.15.3 _pickle in 599 of 606 dump and 595 of 606 load CPU pairs. The median paired speedups were 5.54 and 2.70. A separate public API wall-clock driver on CPU 3 confirmed both directions in 61 of 61 pairs. Protocol 2 takes the standard library fallback. Dense boolean writes regressed about 2% versus the parent. The one-time training call was slower on both operations. Rotating sets of 16 trained layouts benefited in both directions. For the ordinary three-field record, loads still trail msgspec using MessagePack. The latter uses a different format and is excluded from pickle ranks.

Across the eight protocol 5 microbenchmarks the clean build had CPU geometric mean speedups of 1.30 for dumps and 1.11 for loads versus the parent, driven by the new word case. These are limited to the named cases and reference. Interpret the short shared-runner timings using the individual samples and repeated trials. No overall winner or publication is inferred.

## Paired measurements

Ratios above one favor the tested build. Each ratio is computed inside a matched pair before taking the median. Unpaired ranks use the separate medians. The repeated control compares randomized orders followed by their reverse. Each seed contributes 101 samples after 128 warmup calls and four discarded batches. CPU 5 was pinned for all six seeds. The confirmation driver uses five discarded batches and 61 measured pairs after 256 checks.


### final

| Group | Input | Metric | Reference | Faster pairs | Median ratio |
|---|---|---|---|---:|---:|
| pickle-P5 | word | loads_cpu_ns | base | 592/606 | 2.862 |
| pickle-P5 | word | loads_cpu_ns | _pickle | 588/606 | 2.618 |
| pickle-P5 | word | dumps_cpu_ns | base | 601/606 | 5.741 |
| pickle-P5 | word | dumps_cpu_ns | _pickle | 599/606 | 5.266 |
| pickle-P5 | optional | loads_cpu_ns | base | 329/606 | 1.008 |
| pickle-P5 | optional | loads_cpu_ns | _pickle | 586/606 | 2.839 |
| pickle-P5 | optional | dumps_cpu_ns | base | 414/606 | 1.034 |
| pickle-P5 | optional | dumps_cpu_ns | _pickle | 599/606 | 5.120 |
| pickle-P5 | null16 | loads_cpu_ns | base | 288/606 | 0.998 |
| pickle-P5 | null16 | loads_cpu_ns | _pickle | 590/606 | 2.474 |
| pickle-P5 | null16 | dumps_cpu_ns | base | 414/606 | 1.014 |
| pickle-P5 | null16 | dumps_cpu_ns | _pickle | 595/606 | 5.599 |
| pickle-P5 | record | loads_cpu_ns | base | 297/606 | 0.999 |
| pickle-P5 | record | loads_cpu_ns | _pickle | 602/606 | 2.741 |
| pickle-P5 | record | dumps_cpu_ns | base | 409/606 | 1.023 |
| pickle-P5 | record | dumps_cpu_ns | _pickle | 600/606 | 5.055 |
| pickle-P5 | bool16 | loads_cpu_ns | base | 362/606 | 1.016 |
| pickle-P5 | bool16 | loads_cpu_ns | _pickle | 584/606 | 2.380 |
| pickle-P5 | bool16 | dumps_cpu_ns | base | 173/606 | 0.983 |
| pickle-P5 | bool16 | dumps_cpu_ns | _pickle | 601/606 | 5.503 |
| pickle-P5 | ascii16 | loads_cpu_ns | base | 410/606 | 1.024 |
| pickle-P5 | ascii16 | loads_cpu_ns | _pickle | 583/606 | 2.370 |
| pickle-P5 | ascii16 | dumps_cpu_ns | base | 519/606 | 1.202 |
| pickle-P5 | ascii16 | dumps_cpu_ns | _pickle | 598/606 | 5.714 |
| pickle-P5 | rows | loads_cpu_ns | base | 262/606 | 0.989 |
| pickle-P5 | rows | loads_cpu_ns | _pickle | 561/606 | 1.799 |
| pickle-P5 | rows | dumps_cpu_ns | base | 512/606 | 1.076 |
| pickle-P5 | rows | dumps_cpu_ns | _pickle | 600/606 | 5.705 |
| pickle-P5 | mixed | loads_cpu_ns | base | 375/606 | 1.013 |
| pickle-P5 | mixed | loads_cpu_ns | _pickle | 216/606 | 0.942 |
| pickle-P5 | mixed | dumps_cpu_ns | base | 319/606 | 1.001 |
| pickle-P5 | mixed | dumps_cpu_ns | _pickle | 171/606 | 0.891 |

| Group | Input | Metric | Reference | Faster pairs | Median ratio |
|---|---|---|---|---:|---:|
| confirm-P5 | word | loads_wall_us | _pickle | 60/61 | 2.638 |
| confirm-P5 | word | dumps_wall_us | _pickle | 61/61 | 5.380 |
| confirm-P4 | word | loads_wall_us | _pickle | 60/61 | 2.673 |
| confirm-P4 | word | dumps_wall_us | _pickle | 61/61 | 5.282 |
| confirm-P2 | word | loads_wall_us | _pickle | 22/61 | 0.946 |
| confirm-P2 | word | dumps_wall_us | _pickle | 28/61 | 0.990 |

### clean

| Group | Input | Metric | Reference | Faster pairs | Median ratio |
|---|---|---|---|---:|---:|
| pickle-P5 | word | loads_cpu_ns | base | 596/606 | 2.911 |
| pickle-P5 | word | loads_cpu_ns | _pickle | 595/606 | 2.696 |
| pickle-P5 | word | dumps_cpu_ns | base | 601/606 | 6.115 |
| pickle-P5 | word | dumps_cpu_ns | _pickle | 599/606 | 5.538 |
| pickle-P5 | optional | loads_cpu_ns | base | 299/606 | 0.999 |
| pickle-P5 | optional | loads_cpu_ns | _pickle | 602/606 | 2.916 |
| pickle-P5 | optional | dumps_cpu_ns | base | 396/606 | 1.030 |
| pickle-P5 | optional | dumps_cpu_ns | _pickle | 603/606 | 5.278 |
| pickle-P5 | null16 | loads_cpu_ns | base | 296/606 | 0.998 |
| pickle-P5 | null16 | loads_cpu_ns | _pickle | 580/606 | 2.402 |
| pickle-P5 | null16 | dumps_cpu_ns | base | 377/606 | 1.015 |
| pickle-P5 | null16 | dumps_cpu_ns | _pickle | 595/606 | 5.934 |
| pickle-P5 | record | loads_cpu_ns | base | 271/606 | 0.992 |
| pickle-P5 | record | loads_cpu_ns | _pickle | 577/606 | 2.773 |
| pickle-P5 | record | dumps_cpu_ns | base | 388/606 | 1.020 |
| pickle-P5 | record | dumps_cpu_ns | _pickle | 597/606 | 5.355 |
| pickle-P5 | bool16 | loads_cpu_ns | base | 321/606 | 1.008 |
| pickle-P5 | bool16 | loads_cpu_ns | _pickle | 567/606 | 2.365 |
| pickle-P5 | bool16 | dumps_cpu_ns | base | 193/606 | 0.979 |
| pickle-P5 | bool16 | dumps_cpu_ns | _pickle | 600/606 | 5.776 |
| pickle-P5 | ascii16 | loads_cpu_ns | base | 330/606 | 1.012 |
| pickle-P5 | ascii16 | loads_cpu_ns | _pickle | 585/606 | 2.482 |
| pickle-P5 | ascii16 | dumps_cpu_ns | base | 502/606 | 1.176 |
| pickle-P5 | ascii16 | dumps_cpu_ns | _pickle | 601/606 | 6.268 |
| pickle-P5 | rows | loads_cpu_ns | base | 329/606 | 1.007 |
| pickle-P5 | rows | loads_cpu_ns | _pickle | 572/606 | 1.896 |
| pickle-P5 | rows | dumps_cpu_ns | base | 463/606 | 1.063 |
| pickle-P5 | rows | dumps_cpu_ns | _pickle | 602/606 | 5.698 |
| pickle-P5 | mixed | loads_cpu_ns | base | 306/606 | 1.001 |
| pickle-P5 | mixed | loads_cpu_ns | _pickle | 206/606 | 0.935 |
| pickle-P5 | mixed | dumps_cpu_ns | base | 305/606 | 1.001 |
| pickle-P5 | mixed | dumps_cpu_ns | _pickle | 193/606 | 0.896 |

| Group | Input | Metric | Reference | Faster pairs | Median ratio |
|---|---|---|---|---:|---:|
| confirm-P5 | word | loads_wall_us | _pickle | 61/61 | 2.751 |
| confirm-P5 | word | dumps_wall_us | _pickle | 61/61 | 5.479 |
| confirm-P4 | word | loads_wall_us | _pickle | 57/61 | 2.449 |
| confirm-P4 | word | dumps_wall_us | _pickle | 60/61 | 5.495 |
| confirm-P2 | word | loads_wall_us | _pickle | 25/61 | 0.940 |
| confirm-P2 | word | dumps_wall_us | _pickle | 24/61 | 0.924 |

## Cold and polymorphic records

Each trial uses fresh native modules. The single-shape training row measures operation 16, including plan construction. The hot sample covers the next 64 calls. For two or sixteen shapes, the initial phases visit every shape in turn and the shared miss counter means training may occur at different points. Only the rotating series follows 32 consecutive warmup operations per shape and checks every candidate hit. Times are wall nanoseconds per call.

| Group | Input | Metric | Reference | Faster pairs | Median ratio |
|---|---|---|---|---:|---:|
| word-P5-1 | cold | dumps_wall_ns | base | 68/101 | 1.142 |
| word-P5-1 | training | dumps_wall_ns | base | 3/101 | 0.295 |
| word-P5-1 | hot | dumps_wall_ns | base | 98/101 | 5.555 |
| word-P5-1 | rotating | dumps_wall_ns | base | 99/101 | 4.436 |
| word-P5-2 | cold | dumps_wall_ns | base | 70/101 | 1.312 |
| word-P5-2 | training | dumps_wall_ns | base | 100/101 | 1.416 |
| word-P5-2 | hot | dumps_wall_ns | base | 98/101 | 3.970 |
| word-P5-2 | rotating | dumps_wall_ns | base | 98/101 | 4.727 |
| word-P5-16 | cold | dumps_wall_ns | base | 17/101 | 0.669 |
| word-P5-16 | training | dumps_wall_ns | base | 5/101 | 0.721 |
| word-P5-16 | hot | dumps_wall_ns | base | 96/101 | 2.398 |
| word-P5-16 | rotating | dumps_wall_ns | base | 99/101 | 3.725 |
| word-P5-1 | cold | loads_wall_ns | base | 67/101 | 1.176 |
| word-P5-1 | training | loads_wall_ns | base | 3/101 | 0.394 |
| word-P5-1 | hot | loads_wall_ns | base | 95/101 | 2.534 |
| word-P5-1 | rotating | loads_wall_ns | base | 98/101 | 2.388 |
| word-P5-2 | cold | loads_wall_ns | base | 71/101 | 1.203 |
| word-P5-2 | training | loads_wall_ns | base | 78/101 | 1.103 |
| word-P5-2 | hot | loads_wall_ns | base | 61/101 | 1.104 |
| word-P5-2 | rotating | loads_wall_ns | base | 91/101 | 2.496 |
| word-P5-16 | cold | loads_wall_ns | base | 10/101 | 0.476 |
| word-P5-16 | training | loads_wall_ns | base | 1/101 | 0.261 |
| word-P5-16 | hot | loads_wall_ns | base | 77/101 | 1.183 |
| word-P5-16 | rotating | loads_wall_ns | base | 97/101 | 2.405 |

## Separate short ASCII copy experiment

A scratch extension used fixed-width overlapping copies for two to eight byte ASCII keys. It preserved fresh objects in the edge and codec tests. The experiment gained about 4% against its matched candidate control on ordinary record loads and remained behind msgspec. Null16 dumps lost about 2%. It is excluded from PR 55. Its trial patch and driver are in the drivers archive.

| Group | Input | Metric | Reference | Faster pairs | Median ratio |
|---|---|---|---|---:|---:|
| format-context | word | loads_cpu_ns | msgspec | 221/606 | 0.930 |
| format-context | word | dumps_cpu_ns | msgspec | 532/606 | 1.546 |
| format-context | null16 | loads_cpu_ns | msgspec | 419/606 | 1.157 |
| format-context | null16 | dumps_cpu_ns | msgspec | 548/606 | 2.328 |
| format-context | record | loads_cpu_ns | msgspec | 217/606 | 0.935 |
| format-context | record | dumps_cpu_ns | msgspec | 476/606 | 1.286 |
| short-copy-experiment | word | loads_cpu_ns | clean-head-control | 219/303 | 1.044 |
| short-copy-experiment-format | word | loads_cpu_ns | msgspec | 88/303 | 0.964 |
| short-copy-experiment | word | dumps_cpu_ns | clean-head-control | 171/303 | 1.003 |
| short-copy-experiment-format | word | dumps_cpu_ns | msgspec | 276/303 | 1.474 |
| short-copy-experiment | null16 | loads_cpu_ns | clean-head-control | 217/303 | 1.029 |
| short-copy-experiment-format | null16 | loads_cpu_ns | msgspec | 256/303 | 1.217 |
| short-copy-experiment | null16 | dumps_cpu_ns | clean-head-control | 56/303 | 0.978 |
| short-copy-experiment-format | null16 | dumps_cpu_ns | msgspec | 296/303 | 2.268 |
| short-copy-experiment | record | loads_cpu_ns | clean-head-control | 216/303 | 1.043 |
| short-copy-experiment-format | record | loads_cpu_ns | msgspec | 104/303 | 0.978 |
| short-copy-experiment | record | dumps_cpu_ns | clean-head-control | 214/303 | 1.013 |
| short-copy-experiment-format | record | dumps_cpu_ns | msgspec | 267/303 | 1.253 |

## Richards, startup and process controls

| Group | Input | Metric | Reference | Faster pairs | Median ratio |
|---|---|---|---|---:|---:|
| checks | richards | wall_us | base | 1/5 | 0.880 |
| checks | richards | wall_us | CPython | 5/5 | 1.519 |
| checks | richards_super | wall_us | base | 3/5 | 1.032 |
| checks | richards_super | wall_us | CPython | 5/5 | 1.210 |
| repeated | richards_super | wall_us | base | 3/7 | 0.938 |
| repeated | richards_super | wall_us | CPython | 6/7 | 1.258 |
| repeated | richards | wall_us | base | 4/7 | 1.051 |
| repeated | richards | wall_us | CPython | 6/7 | 1.618 |
| startup | stdlib | wall_us | base | 13/21 | 1.105 |
| startup | stdlib | wall_us | CPython | 9/21 | 0.985 |
| startup | import | wall_us | base | 12/21 | 1.062 |
| startup | startup | wall_us | base | 10/21 | 0.993 |
| startup | startup | wall_us | CPython | 11/21 | 1.019 |
| startup | first | wall_us | base | 9/21 | 0.962 |
| startup | first | wall_us | CPython | 2/21 | 0.690 |
| restart | stdlib | wall_us | base | 12/21 | 1.055 |
| restart | stdlib | wall_us | CPython | 14/21 | 1.079 |
| restart | import | wall_us | base | 6/21 | 0.932 |
| restart | startup | wall_us | base | 11/21 | 1.043 |
| restart | startup | wall_us | CPython | 12/21 | 1.104 |
| restart | first | wall_us | base | 11/21 | 1.014 |
| restart | first | wall_us | CPython | 4/21 | 0.741 |
| Richards-controls | richards | cpu_ns | base | 14/31 | 0.987 |
| Richards-controls | richards_super | cpu_ns | base | 14/31 | 0.968 |

## Compatibility and coverage

The specialized path requires GIL-enabled Linux x86-64 and matching exact builtins, memo layout and readable protocol 4 or 5 frames. Mismatched widths, unsupported combinations and hooks use the existing fallback. Byte identity, negative zero, aliasing, key freshness, invalid frames, protocol 5 buffers, custom hooks, cyclic objects and reversible imports were exercised. Unpickling still requires trusted input. The two PGO builds each passed 28 codec and 74 port tests, 245760 arithmetic comparisons, 131584 two-byte comparisons, and 37262 extra boundary and identity checks. The CPython suite ran 1310 cases including 60 skips. The eight cross-version builds rebuilt the codec with matching installed cores. Free-threaded tests exercise fallback.

coverage.csv records counts, missing partitions, last ledger timestamps and age for the installed pyperformance manifest. The clean candidate covers 97 workloads, with 56 also measured for both the parent and stock interpreter. These are fixed-loop screens with one selected task per benchmark. The other 41 have candidate-only coverage. Individual workloads may use standard-library code. Repeated and initial observations remain separate. Compiler adapters may delegate to their runtime. Build times for reused compiler artifacts are unavailable. Cinex was not identified as a runnable separate implementation. No score is assigned for a missing comparison.

The wider pickle screen runs engines sequentially on CPU 7 with 24 warmup batches and 21 measured rounds. Within each engine the operation order alternates. Jython 2.7.5 runs protocol 2 only. Its standard pickle and cPickle results are separate and cannot establish Python 3 compatibility. The Java version is in meta.json, command lines are in runmeta and the five cold launches of each selected interpreter are in cold-runtime.jsonl. MessagePack, marshal, orjson, NumPy and Arrow use distinct formats. The published Psyco3 lacks this native API and runs the ordinary pickle path.

## Reproduction

Run python3 replay.py with CPython 3.12 to reproduce timings.csv, paired.csv and geomeans.csv from the raw gzip archives. Each raw archive maps paths to their original ledger texts with normalized workspace paths. Adapt /opt/experiment and /opt/runtimes to matching installations to rerun the drivers. Use GCC, PSYCO_PGO=1 and PYTHON_JIT=0 unless a ledger specifies otherwise. The competition harness comes from the benchmark history branch. Exact versions, flags, code and installed sizes are in the metadata and engine configurations. Timings include medians, MAD, p95 and population standard deviation. Sign tests are unadjusted and successive samples can be correlated. Resource measurements include process overhead. The allocation screen counts retained traced blocks, not cumulative allocation traffic.
