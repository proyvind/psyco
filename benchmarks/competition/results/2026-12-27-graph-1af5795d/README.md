# Guarded graph JIT on 27 December 2026

[PR #45](https://github.com/proyvind/psyco/pull/45) integrated as 1af5795d0a018d04d87fd54db285f7f87cd8502c. The reviewed tree c048c592b8c6a42dc7848bbe138e1dd17e90933f is identical to the merge tree. The earlier devel revision was 766e1cd3.

## Result

On 24 independent three-field records, Psyco took 1.221 µs for dumps and 2.532 µs for loads. Those medians were 1.95× and 1.43× faster than msgspec MessagePack, 2.16× and 1.99× faster than orjson and 4.19× and 1.76× faster than CPython _pickle. These records share their schema keys but have separate dictionary objects. For this workload, both Psyco operations were faster than each rival in at least 60 of the 63 paired rounds.

Psyco recorded the lowest median in 13 of 14 operation and case combinations. The exception is decoding a single three-field record, where msgspec took 0.106 µs and Psyco took 0.163 µs. The last three cases deliberately reuse record objects. JSON and MessagePack expand these references, whereas pickle preserves identity. Their speed ratios include that difference in data representation.

## Method

Run the [graph benchmark](https://github.com/proyvind/psyco/blob/1af5795d0a018d04d87fd54db285f7f87cd8502c/benchmarks/pickle_graph.py) three times on the installed merge build, with PYTHONHASHSEED set to 1, 19 and 51. External Linux x86-64, Intel Xeon Platinum 8573C, CPython 3.12.16, GCC, GIL enabled, msgspec 0.23.0 and orjson 3.13.0. Each run pins one CPU, warms each operation with 256 calls, then randomizes operation order for 21 rounds of 2,500 calls each. The comparison uses protocol 5 in both pickle implementations. Results describe hot calls on this shared machine. They exclude cold compilation and do not establish gains for arbitrary Python objects.

The CSV shows median microseconds per operation over all 63 rounds. A ratio above one favors Psyco. The compressed JSON lines contain all 168 measurement rows with sample arrays, sizes and per-case JIT deltas. Each delta is repeated across the eight rows of the same case and seed. Count it once. All 21 cases across seeds showed 52,500 native hits in each direction and zero recompilations during the timed intervals.

## Regression controls

Eight interpreter configurations passed all 104 pickle and 349 port checks on the PR. CPython 3.15.3 and adapter tests passed 1,250 with 60 skips. 25,600 changing graphs matched the original codec under both UBSan on 3.12 and debug allocation on 3.15. A trial combination with PR #46 at a73e981c passed all 17 pickle and 39 port tests on 3.12. [GitHub CI](https://github.com/proyvind/psyco/actions/runs/52120456152) built both Linux architectures and the source distribution.

The separate pyperformance 1.14.0 fixed-loop screen completed 105 observations. It showed high variance, including slower generic pickle and pickle_dict medians. An additional alternating in-process comparison of the old and new modules over 71 CPU-time pairs per workload measured old/new ratios of 0.984 for pickle, 1.027 for unpickle, 1.004 for pickle_dict, 1.052 for pickle_list and 0.965 for unpickle_list. These are controls, with no claim of general speedup or a proof of zero regressions.

