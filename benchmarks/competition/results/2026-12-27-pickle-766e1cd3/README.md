# A0 pickle results on 27 December 2026

The clean CPython 3.15.3 build of [766e1cd3](https://github.com/proyvind/psyco/commit/766e1cd3acfa40935d3e248f360591a6c7d1700a) won all 21 paired trials for each operation on the protocol 5 nested integer lists. The code tree is identical to [PR 44](https://github.com/proyvind/psyco/pull/44) at 755dca5. The old devel baseline is 92515135. This build is unpublished.

| Paired case, protocol 5 | _pickle dumps µs | Psyco dumps µs | _pickle loads µs | Psyco loads µs |
| --- | ---: | ---: | ---: | ---: |
| Nested lists | 5.2291 | 1.3978 | 4.2874 | 2.1312 |
| 512 small integers | 8.295 | 2.500 | 5.796 | 3.289 |
| Mixed integer widths | 4.138 | 1.343 | 2.896 | 1.216 |
| Late negative integer | 3.838 | 1.184 | 3.158 | 1.495 |
| Dictionaries in a list | 4.775 | 4.706 | 3.785 | 3.724 |

## Reproduction and interpretation

- External Linux x86-64, Intel Xeon Platinum 8573C, one pinned CPU for the codec timing loop, CPython JIT off for the paired run. GCC with PSYCO_PGO=1. Shared machine timings can vary. Each value is a median per call. Nested lists contain ten pairs of separate lists of integers 0 through 9.
- Run benchmarks/pickle_confirm.py on the installed build. It alternates the original and routed functions, with two warm-up pairs and 21 timed pairs of 2,400 calls per operation. Ratios of medians on nested lists were 3.74x for dumps and 2.01x for loads. The PR build reached 3.66x and 1.96x. The same cases on protocol 2 use CPython. Several control medians moved both ways and no general improvement is claimed.
- matrix.csv combines paired CPython and Psyco results with a separate exploratory screen from benchmarks/pickle_matrix.py. Its seven-sample JIT rows are particularly sensitive to warm-up. Prefer warmed.csv for the nested list cross-runtime comparison. Run warm.py in stock mode on GraalPy Native 25.6.5.1, PyPy 8.1.1 and Jython 2.7.5, and in psyco mode on the integrated CPython build. That test uses 24 warm-up batches and 21 samples, with 128 calls per batch except 16 for Jython pure pickle. Jython only supports the protocol 2 comparison here. Neither protocol 2 nor free-threaded builds use the native specialization.
- Cython, Nuitka and Numba rows measure wrappers calling CPython pickle. Other formats including Arrow and NumPy use different representations and semantics. The msgspec MessagePack encoder was faster than Psyco on the nested list in the screen. No universal leaderboard follows from this sample.
- pyperformance.csv summarizes the seven pickle workloads from pyperformance 1.14.0 on the PR tree, five runs per engine, 16 loops and three samples after warm-up. All 105 runs completed. A further 17 rounds of pickle_dict with 96 loops gave 10 candidate wins over old devel and a median paired speed ratio of 1.033. Dictionary performance remains inconclusive. Pure Python without the C module was slower than stock CPython in the short screen.
- raw.jsonl.gz contains 364 observations. The series field distinguishes the PR confirmation (confirm5), merge (integrated), screen (including v5), longer warm-up (warm-*), pyperformance5 and dict-repeat. Timing samples ending in _seconds and arrays named dumps and loads are in seconds.
- PR testing covered CPython 3.10–3.15 and free-threaded 3.14t/3.15t. A fresh install after merge passed 9 pickle and 74 project tests, 1,250 CPython and adapter tests with 60 skipped, 20,000 randomized protocol 4/5 checks, 245,760 arithmetic comparisons and 1,372 predicate comparisons. CI built both x86-64 and arm64 [wheels](https://github.com/proyvind/psyco/actions/runs/52118516161). These measurements do not establish complete equivalence on every interpreter.
