# Pickle writer compilation for read-trained plans

PR 60 candidate `b7641c63a5773af24381f6ced6afcf52aab85d17` was compared with `b528bc132081b0dc0a79e830f27c23a48f4a0b2f`. The oldest reference is PyPI 1.7.0a8 from `f170744c`. The previous integrated source is `03efa05e`. The tested tree is `09ff2a48479533e098df18b2d10269e6f47b7302`.

GitHub merged this tree as `ecf909bd76775ca78bc9afc996d7f09431773aa7`. A separate build installed the exact merged tree under CPython 3.15.3. The two build records below are independent. The contributor review is a COMMENT on the tested commit. Source distribution, Linux x86-64 and Linux AArch64 checks passed.

Reader plans validate the fixed bytes of pickle protocol 4 and 5 frames. A writer compiled from a read-trained plan is installed after the first matching dump validates its Python values. Dump-trained plans compile when learned. If changing a mapping to executable fails, the memory is released, the read plan remains usable and dumps fall back to CPython.

## Cold reader and first following dump

Timings are medians in microseconds. Each cell has 31 paired fresh process trials with randomized order, fixed hash seeds and CPU affinity. Reading includes the 16 calls that train the first plan. The first dump pays the writer compilation cost. Executable KiB comes from anonymous executable mappings in the process. It excludes other RSS.

### Candidate

| Protocol | Input | Learn base µs | Learn tested µs | First dump base µs | First dump tested µs | Reader base KiB | Reader tested KiB | Read and first write ratio |
|---|---|---|---|---|---|---|---|---|
| 4 | record | 50.42 | 36.84 | 2.56 | 17.25 | 4 | 0 | 0.955 |
| 4 | aliased list of records | 58.35 | 42.22 | 2.15 | 16.39 | 4 | 0 | 0.996 |
| 5 | record | 50.23 | 34.97 | 2.54 | 16.97 | 4 | 0 | 1.012 |
| 5 | aliased list of records | 56.71 | 41.39 | 2.07 | 16.73 | 4 | 0 | 0.973 |

### Clean merge

| Protocol | Input | Learn base µs | Learn tested µs | First dump base µs | First dump tested µs | Reader base KiB | Reader tested KiB | Read and first write ratio |
|---|---|---|---|---|---|---|---|---|
| 4 | record | 45.39 | 29.41 | 2.33 | 16.59 | 4 | 0 | 1.064 |
| 4 | aliased list of records | 50.06 | 38.29 | 1.85 | 14.26 | 4 | 0 | 0.963 |
| 5 | record | 40.73 | 30.57 | 2.03 | 16.42 | 4 | 0 | 0.878 |
| 5 | aliased list of records | 52.05 | 38.41 | 1.97 | 14.82 | 4 | 0 | 0.969 |

## Steady pickle controls

The paired ratio divides the comparator CPU time by the tested CPU time. MessagePack uses a separate wire format and does not enter the pickle compatibility ranking. Warm runs with a copied baseline binary exposed placement and host variation. The cold reader improvement is visible across both shapes and protocols. The warm results do not establish a new competitive lead.

### Candidate repeat

| Workload | Comparator | Pairs | Comparator median ns | Paired speedup | Faster pairs |
|---|---|---|---|---|---|
| ascii16 | Integrated devel PGO | 408 | 2914.22 | 0.922 | 185 |
| ascii16 | PyPI 1.7.0a8 | 408 | 3223.39 | 0.991 | 200 |
| ascii16 | Previous integrated 03efa05e | 408 | 3134.63 | 0.928 | 191 |
| ascii16 | CPython _pickle | 408 | 8425.37 | 2.528 | 378 |
| ascii16 | msgspec MessagePack | 408 | 3194.76 | 0.933 | 189 |
| record | Integrated devel PGO | 408 | 921.71 | 1.044 | 213 |
| record | PyPI 1.7.0a8 | 408 | 915.13 | 1.079 | 222 |
| record | Previous integrated 03efa05e | 408 | 853.26 | 1.0 | 204 |
| record | CPython _pickle | 408 | 2846.87 | 3.389 | 387 |
| record | msgspec MessagePack | 408 | 1019.13 | 1.149 | 227 |

### Candidate with identical-binary control

| Workload | Comparator | Pairs | Comparator median ns | Paired speedup | Faster pairs |
|---|---|---|---|---|---|
| ascii16 | Integrated devel PGO | 408 | 3124.06 | 1.001 | 204 |
| ascii16 | Identical control copy | 408 | 3228.23 | 1.03 | 212 |
| ascii16 | CPython _pickle | 408 | 8426.9 | 2.685 | 376 |
| ascii16 | msgspec MessagePack | 408 | 3180.53 | 0.988 | 200 |
| record | Integrated devel PGO | 408 | 940.89 | 0.983 | 198 |
| record | Identical control copy | 408 | 863.02 | 0.954 | 188 |
| record | CPython _pickle | 408 | 2913.3 | 3.001 | 379 |
| record | msgspec MessagePack | 408 | 909.23 | 0.972 | 200 |

### Clean merge

| Workload | Comparator | Pairs | Comparator median ns | Paired speedup | Faster pairs |
|---|---|---|---|---|---|
| ascii16 | Integrated devel PGO | 408 | 1852.96 | 1.01 | 206 |
| ascii16 | PyPI 1.7.0a8 | 408 | 2053.33 | 1.057 | 212 |
| ascii16 | Previous integrated 03efa05e | 408 | 1746.52 | 0.924 | 186 |
| ascii16 | CPython _pickle | 408 | 5436.39 | 2.7 | 360 |
| ascii16 | msgspec MessagePack | 408 | 2013.74 | 1.02 | 207 |
| record | Integrated devel PGO | 408 | 446.73 | 0.969 | 190 |
| record | PyPI 1.7.0a8 | 408 | 419.57 | 0.937 | 196 |
| record | Previous integrated 03efa05e | 408 | 453.25 | 0.905 | 191 |
| record | CPython _pickle | 408 | 1610.36 | 3.35 | 353 |
| record | msgspec MessagePack | 408 | 482.8 | 0.973 | 192 |

## Correctness and coverage

All 12 existing externally hosted environments passed the release smoke against installed PyPI 1.7.0a8.

There were 31 codec tests and 75 port checks on x86-64 CPython 3.15.3, 20,000 pickle comparisons, 245,760 mixed-arithmetic comparisons and 1,372 predicate comparisons. The upstream CPython pickle run included 1,310 tests and 60 skips. Eight ABI checks covered 248 codec tests and 357 port checks. The forced executable-protection failure was exercised under UBSan. The core JIT text and the installed Python support sources matched between base and candidate.

- Matched pyperformance cases vs Integrated devel PGO has 97 of 97 and a paired geometric mean of 1.0408×.
- Matched pyperformance cases vs CPython 3.15 has 97 of 97 and a paired geometric mean of 0.9641×.
- Runtime configurations has 14 engines and 42 observations.
- Thread configurations has 11 engines and 33 observations.

The screen includes CPython with and without its JIT, PyPy, CinderX, GraalPy, Jython, and the Nuitka, Numba and Cython adapters. Jython 2.7.5 used the OpenJDK version and JVM flags in the manifest. These Jython results cover comparable Python 2.7/3 workloads. The specialized compiler results use their own ranking. No runnable Cinex entry was resolved. This run measured executable mappings, peak RSS where available and extension sizes. Detailed allocator profiling is in the preceding history and has no fresh result here.

The full pyperformance screen uses the candidate, baseline and plain CPython. The smaller workload and startup matrices cover other engines. Several suites shared the host on distinct logical CPUs. Treat modest wall-time movements as screening results. Cold and steady controls use pinned CPU placement and paired order.
Run `python3 replay.py` to regenerate the CSV files from the raw observations. A ratio appears only when both sides of a comparison have results. Coverage counts and timeout rows remain visible. The read and write timing tables are independent of suite wall-clock measurements.

# Origin exclusion in native proxies

PR 61 was tested on `afbc94757b74bc4c29bd9cd1f3ee630af6de2847` against `ecf909bd76775ca78bc9afc996d7f09431773aa7`. The source tree is `296293e09e882781e25589226c4771987a1d0202`.
 GitHub integrated the tested tree at `8f6fa5d8502b11b0e76a68065334d3e59e2e6604`. The final tests and timings used a separate install from that merge tree.

The original 3.15 behavior could leave a warmed copy eligible after its original code was explicitly excluded. The initial fix reached direct copies. The final fix also reaches nested copies, preserving the independent selection of siblings. Code extras hold non-owning links. Releasing either endpoint unlinks it. Explicit exclusion consumes the links as a worklist, while ordinary calls continue to read the existing selection flag.

Tests covered 76 port checks, 245,760 mixed arithmetic outcomes, 1,372 predicate comparisons, 31 pickle tests, 20,000 pickle comparisons and 1,310 upstream pickle tests with 60 skips. 1,200 lifetime checks and a chain of 256 aliases passed under ASan and UBSan on the candidate. The prior build failed the original-exclusion oracle. The clean CPython 3.15.3 free-threaded installation completed 42 portable checks and 31 codec tests with the GIL disabled. Sixteen subinterpreter instances each exercised the origin and nested lifetime oracle.

## Candidate head

| Workload | Pairs | Base CPU ns | Tested CPU ns | Paired speedup | Faster pairs |
|---|---|---|---|---|---|
| first_call | 83 | 61464.51 | 61532.69 | 0.9974 | 41 |
| new_source | 83 | 1332.1 | 1333.94 | 0.9884 | 41 |
| shared_source | 83 | 1216.13 | 1209.94 | 0.9974 | 41 |
| warm_call | 83 | 37.42 | 38.0 | 0.9956 | 39 |

## Clean integrated build

| Workload | Pairs | Base CPU ns | Tested CPU ns | Paired speedup | Faster pairs |
|---|---|---|---|---|---|
| first_call | 83 | 332983.23 | 346751.86 | 0.9703 | 34 |
| new_source | 83 | 8688.15 | 10211.94 | 0.905 | 37 |
| shared_source | 83 | 9239.31 | 8742.95 | 1.036 | 45 |
| warm_call | 83 | 261.22 | 237.37 | 1.1215 | 51 |

### Distinct source proxy creation control

Each trial creates 3,000 proxies on core 7. The A/A run starts two processes from the same base install.

| Comparison | Metric | Pairs | Base median | Tested median | Paired speedup | Faster pairs |
|---|---|---|---|---|---|---|
| Base vs clean integration | wall_ns | 61 | 9069.35 | 8477.47 | 1.0459 | 38 |
| Base vs clean integration | cpu_ns | 61 | 8249.56 | 8193.08 | 1.0358 | 36 |
| Base vs clean integration | peak_rss_kib | 61 | 18664.0 | 19500.0 | 0.9571 | 0 |
| Identical baseline A/A | wall_ns | 61 | 8123.42 | 8457.37 | 0.969 | 24 |
| Identical baseline A/A | cpu_ns | 61 | 7982.25 | 8362.87 | 0.9742 | 23 |
| Identical baseline A/A | peak_rss_kib | 61 | 18680.0 | 18664.0 | 1.0009 | 61 |

### Profile adapter pickle control

| Build | Workload | Pairs | Base CPU ns | Tested CPU ns | Paired speedup | Faster pairs |
|---|---|---|---|---|---|---|
| Candidate head | pickle | 31 | 203014148 | 192129812 | 1.0201 | 17 |
| Candidate head | pickle_dict | 31 | 119599944 | 118923398 | 0.9853 | 15 |
| Candidate head | unpickle | 31 | 231090736 | 216131464 | 1.0355 | 20 |
| Clean integrated build | pickle | 31 | 153196846 | 140509185 | 1.0116 | 18 |
| Clean integrated build | pickle_dict | 31 | 91973007 | 89899226 | 0.9971 | 14 |
| Clean integrated build | unpickle | 31 | 209162908 | 197761459 | 1.0352 | 17 |

- Matched pyperformance cases vs Integrated devel PGO has 97 of 97 and a paired geometric mean of 1.0123×.
- Matched pyperformance cases vs CPython 3.15 has 97 of 97 and a paired geometric mean of 0.9642×.
- Runtime configurations has 14 engines and 42 observations.
- Thread configurations has 11 engines and 33 observations.

## Coverage limits

| Area | Coverage and reason |
|---|---|
| Jython 2.7.5 | Comparable Richards, arithmetic, recursion, objects, collections, text, threaded queue and startup have measurements. Python 3-only suite cases are unsupported. |
| GraalPy, PyPy, CinderX and CPython JIT | Startup, broad kernel and threaded tests were measured. The full pyperformance suite was run only with the three primary configurations in this pass. |
| Cython, Numba and Nuitka | Specialized compiler ratios are separate. The Numba adapter covers its seven numeric kernels. The others have twelve comparable kernels. The threaded adapter did not use these compilers. |
| Pickle-specific alternatives | The warmed record comparisons cover CPython _pickle and the compared Psyco3 builds. Msgspec used MessagePack. Cloudpickle, dill and additional runtime-specific pickle cases were outside this measurement pass. |
| Cinex | No identified runnable configuration was available. |
| Allocations and deeper concurrency | No fresh allocation profile or subinterpreter throughput benchmark in this pass. The subinterpreter checks test correctness. The threaded queue has runtime measurements. |
