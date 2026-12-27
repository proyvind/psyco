# Integer lists in Psyco3 pickle, 27 December 2026

## Scope and reproduction

PR 57 targeted dumps on exact integer lists. The previous integrated build was 21b5d2d382ccbf86a79a1d26d39bb5538e1bd6cb. The reviewed candidate 203d4815c52bafa7d86fa798013a43ce912db71a (ready) and the clean merge f170744c9cec9a768e0c43ea3923003a01270ce7 (clean) share tree 02101fa9d92ac3a19065e750035dfea8917209ab. Each had its own PGO build and offline installation. The previous control in the broad screen was 5311afc1. Psyco3 1.7.0a7 lacks the native pickle API and used its stock path. The checked-out version 1.7.0a8 is an unpublished candidate.

Run python3 replay.py under CPython 3.12.16 to rebuild and compare paired.csv, timings.csv and geomeans.csv byte for byte. Each raw gzip contains a JSON mapping of relative ledger paths to their original text with environment paths normalized. The drivers.json.gz mapping includes compare.py, matrix and integer drivers, checks, patches and runner commands. Map /opt/experiment and /opt/runtimes to matching installations first. Use the suite and startup drivers in benchmarks/competition. The controls are CPython 3.15.3 with PYTHON_JIT=0 unless explicitly enabled, GCC 14.2, Linux x86-64. See meta.json for build sizes, CPU, versions, UTC completion times, compiler metadata and text hashes. Microbenchmarks use fixed affinity, GC disabled and six hash seeds. Within each block compare.py reverses a random order for two passes after warming 128 calls, then discards four rounds. Each case retains 101 rounds per seed. Results are per-operation CPU nanoseconds or wall nanoseconds, with no subtraction of loop overhead.

## Protocol 5 results

Medians of paired CPU ratios above one favor the tested build. Counts are successful pairs against the previous build. The format column uses msgspec MessagePack and only compares equivalent data, with a different wire format. The integer cases convert from or to Python lists.

| Build | Case | Operation | Tested ns | Base ns | Base ratio | Faster | _pickle ratio | Format ratio |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ready | bytes999 | dumps | 1100.1 | 3231.5 | 2.953 | 582/606 | 9.845 | 3.233 |
| ready | bytes999 | loads | 3700.9 | 3705.9 | 1.002 | 322/606 | 1.738 | 1.827 |
| ready | range999 | dumps | 1242.2 | 3629.1 | 2.929 | 591/606 | 8.593 | 3.558 |
| ready | range999 | loads | 3975.2 | 3971.7 | 1.002 | 319/606 | 1.734 | 1.859 |
| ready | signed | dumps | 1146.0 | 1873.5 | 1.636 | 567/606 | 4.299 | 1.985 |
| ready | signed | loads | 3378.4 | 3359.7 | 0.995 | 267/606 | 1.495 | 1.365 |
| ready | wide | dumps | 684.9 | 737.1 | 1.085 | 508/606 | 2.653 | 1.405 |
| ready | wide | loads | 1921.3 | 1923.9 | 1.002 | 311/606 | 1.404 | 1.212 |
| ready | fallback | dumps | 1712.3 | 1705.6 | 1.000 | 304/606 | 0.969 | 0.339 |
| ready | fallback | loads | 1373.2 | 1371.3 | 0.998 | 284/606 | 0.926 | 0.810 |
| ready | record | dumps | 87.0 | 85.8 | 0.984 | 195/606 | 4.866 | 1.262 |
| ready | record | loads | 151.4 | 152.8 | 1.009 | 355/606 | 2.750 | 0.913 |
| clean | bytes999 | dumps | 2264.1 | 5561.3 | 2.449 | 579/606 | 8.490 | 2.802 |
| clean | bytes999 | loads | 5596.5 | 5508.4 | 0.992 | 275/606 | 2.006 | 2.507 |
| clean | range999 | dumps | 2470.5 | 6141.1 | 2.494 | 571/606 | 8.007 | 2.883 |
| clean | range999 | loads | 5994.9 | 5969.0 | 0.998 | 297/606 | 1.929 | 2.375 |
| clean | signed | dumps | 1889.0 | 2890.4 | 1.538 | 526/606 | 4.460 | 1.881 |
| clean | signed | loads | 6371.5 | 6244.3 | 0.990 | 287/606 | 1.640 | 1.628 |
| clean | wide | dumps | 1160.8 | 1226.0 | 1.059 | 458/606 | 2.835 | 1.512 |
| clean | wide | loads | 3672.8 | 3707.1 | 1.002 | 309/606 | 1.530 | 1.453 |
| clean | fallback | dumps | 3498.0 | 3445.0 | 0.998 | 291/606 | 0.966 | 0.323 |
| clean | fallback | loads | 2563.0 | 2567.2 | 1.000 | 304/606 | 0.935 | 0.882 |
| clean | record | dumps | 175.9 | 177.4 | 1.012 | 343/606 | 5.485 | 1.273 |
| clean | record | loads | 362.4 | 357.3 | 0.991 | 286/606 | 2.832 | 0.981 |

The byte-range list cycles through 0..255. The range case covers 0..998. The signed case interleaves six widths including INT32_MIN. Wide repeats 2**30. The 40-bit fallback uses the standard library and remains slower than the direct reference. An integer of value 2**100 was excluded from the shared format trial when msgspec rejected it. It remains in correctness tests. The operation labeled record uses a three-field dictionary. See validation-P5 for the additional 303 pairs on CPU 1, and confirm-P5 for direct public API measurements. Different simultaneous suite loads affected absolute timings, so use matched pairs within each build. No universal speed claim follows.

## Confirmation and controls

The main pairs used CPU 5. A separate repeat on CPU 1 measured 303 pairs per operation. A second startup run used 31 observations per engine. The extra suite block on CPU 1 used 11 rounds and three loops on the four key workloads. Cold times include the interpreter and use a different harness from the warmed pickle screen. Startup, first result and generic runtime metrics can move with concurrent load. The narrow writer optimization does not change the arithmetic JIT, proxy dispatch or interpreter startup.

| Repeat | Metric | Base ratio | CPython ratio |
| --- | --- | ---: | ---: |
| bytes999 | dumps_cpu_ns | 2.939 | 9.696 |
| range999 | dumps_cpu_ns | 2.921 | 8.460 |
| signed | dumps_cpu_ns | 1.623 | 4.235 |
| wide | dumps_cpu_ns | 1.088 | 2.620 |
| fallback | dumps_cpu_ns | 1.001 | 0.970 |
| pickle_list | wall_us | 1.993 | 8.123 |
| unpickle_list | wall_us | 1.001 | 1.895 |
| richards | wall_us | 1.025 | 1.700 |
| richards_super | wall_us | 1.029 | 1.217 |
| startup | wall_us | 0.982 | 1.010 |
| import | wall_us | 0.991 | n/a (no psyco) |
| stdlib | wall_us | 0.983 | 1.003 |
| first | wall_us | 0.996 | 0.709 |

## Coverage and limitations

The suite uses nine workloads with five rounds each and 88 with two rounds. The same CPU was used for all engines of a given workload. These short parallel screens are sensitive to contention and order effects. coverage.csv lists each workload. suite.csv pools equal-weight per-workload ratios. exceptions.csv retains failed attempts. Two loopback drivers originally competed for port 8882. The affected candidate SSL observations were repeated separately. The integrated plan serializes both drivers. The initial screen startup lacked pyperformance on its import path and produced no samples. The corrected screen used the matching dependency directory. The candidate Jython run resumed after the failed suite launch, keeping only completed ledgers.

| Build | Comparator | Workloads | Faster medians | Geometric mean |
| --- | --- | ---: | ---: | ---: |
| ready | base | 97 | 51 | 1.03534 |
| ready | CPython | 97 | 32 | 0.92691 |
| clean | base | 97 | 53 | 1.04274 |
| clean | CPython | 97 | 33 | 0.92385 |

The general and thread groups include separate interpreters, compiler adapters, startup, first useful result, warmup and steady execution where the harness supports them. Prebuilt compiler adapters were reused. There are no new compilation-time measurements. Cinex was unavailable. Jython 2.7.5 uses only compatible workloads and pickle protocol 2. The JVM settings are -XX:ActiveProcessorCount=1 -Xmx1g -Dpython.cachedir.skip=true. The Java version is in meta.json. The Jython pickle driver uses 24 warmup batches followed by 21 samples. Startup and process memory are separate from warmed.csv.gz. GraalPy uses the Oracle native runtime. Other formats and array libraries have separate groups. Unsupported or missing entries are unranked. Ranks only compare observed values in each group. Timings include median, median absolute deviation, p95 and population standard deviation. Paired sign tests are unadjusted. regressions.csv lists every paired slowdown relative to the base, including small effects. Repeated measurements on one host cannot establish general hardware portability.

## Experiments and safety checks

Pre was an unprofiled extension replacement on a PGO core. Stage used compact conversion per item. Prefix stopped at the first noncompact or signed value outside the unsigned 16-bit range. Final still stopped at a noncompact integer. These are discarded trials. Ready and clean use checked conversion for wider integers within the reserved region. Only that change and its regression tests entered devel. Direct is a separate unmerged experiment reading validated scalar payloads directly on the single-record path. Its base is f170744c compiled with matched -O3 flags. Its validation-P5 cases rotate 32 different payloads. The msgspec gap changed direction between fixed and rotating frames, so no reproducible lead is claimed.

The two primary installs passed 30 codec tests, 74 port checks, 245760 arithmetic comparisons, 1372 predicate comparisons, 20000 random cases, 17280 integer streams and 3084 writer boundary frames. The CPython pickle suite ran 1310 with 60 skips. Codec checks on eight configurations used matching existing core binaries, including free-threaded builds where stock fallback is expected. Hooks, protocol 5 buffers, malformed inputs, key identity and aliases are covered by targeted tests. Full compatibility remains unproven. Graph JIT requires GIL-enabled Linux x86-64. Only unpickle trusted data.

## Additional checks

Four workloads with large wall-time differences in the short screen were run again in isolation from the suite on CPU 1. Each of the seven rounds ran a new process per implementation with one loop and three samples. These selected checks are separate from the 97-workload geometric mean. Earlier trials and all observed slowdowns remain in the data. The followup group in the timing and paired tables includes CPU and RSS.

| Workload | vs base | Wins vs base | vs CPython |
| --- | ---: | ---: | ---: |
| spectral_norm | 1.002 | 4/7 | 0.799 |
| tornado_http | 1.005 | 5/7 | 0.928 |
| mdp | 1.050 | 6/7 | 0.952 |
| async_tree_cpu_io_mixed_tg | 1.185 | 4/7 | 0.901 |

## Single-record follow-up

The separate Combo trial applies the earlier short ASCII key copy experiment to Direct. Both are unmerged, using the same -O3 control from f170744c. Combopgo is the same Combo source rebuilt with PGO, compared against the integrated PGO installation. The two control builds are distinct. Fixed and rotating data are different workloads. The latter rotate through 32 payloads with equal shape. The msgspec column measures MessagePack over equivalent input. All ratios are paired CPU medians. Both variants passed 30 codec tests plus the word and stream checks. Results from these experiments are excluded from comparisons of integrated builds.

| Trial | Payload | Pairs | vs control | vs msgspec |
| --- | --- | ---: | ---: | ---: |
| direct | fixed | 606 | 1.011 | 0.984 |
| direct | rotating | 303 | 1.030 | 1.011 |
| combo | fixed | 606 | 1.063 | 1.036 |
| combo | rotating | 303 | 1.052 | 1.020 |
| combopgo | fixed | 606 | 1.063 | 1.041 |
| combopgo | rotating | 303 | 1.076 | 1.039 |

Fixed record dumps also need checking. Paired ratios against the matching base were direct 0.958, combo 0.952, combopgo 0.999. The unprofiled Combo trial showed a slowdown. Do not promote a decode-only result without resolving the write-side tradeoff.

The additional PGO check on CPU 3 reverses module loading order while keeping the baseline and candidate columns unchanged. Both screens used 606 pairs per case. These are comparisons to the integrated version, separate from the suite.

| Case | Operation | PGO on CPU 2 | PGO on CPU 3 |
| --- | --- | ---: | ---: |
| range999 | dumps | 0.964 | 0.962 |
| range999 | loads | 0.998 | 1.001 |
| bytes999 | dumps | 0.995 | 1.000 |
| bytes999 | loads | 1.000 | 0.999 |
| signed | dumps | 0.998 | 1.047 |
| signed | loads | 0.999 | 1.002 |
| record | dumps | 0.999 | 1.025 |
| record | loads | 1.063 | 1.059 |
| word | dumps | 1.001 | 1.024 |
| word | loads | 1.066 | 1.062 |
| mixed | dumps | 0.999 | 1.000 |
| mixed | loads | 0.991 | 0.990 |

Keep Combo out of devel. The range999 dumps regression repeated on both CPUs even though the short record decode improved. GNU nm found put_list at 0x33c0 with size 0x40f in both PGO binaries. Its normalized disassembly matched after removing relocation targets and RIP displacements. The dumps symbol moved from 0x5900 to 0x62e0 and changed size from 0x4b2 to 0x492. The cause of the regression is unresolved.
