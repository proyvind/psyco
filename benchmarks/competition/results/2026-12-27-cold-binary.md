# Cold arithmetic plans

PR [#40](https://github.com/proyvind/psyco/pull/40) avoids loading the general disassembler for four exact two-argument expressions. The matcher uses complete runtime bytecode templates. Division still has only a floating-point plan. Reversed operands and a second arithmetic operation are controls for the general compiler.

Candidate 1344bcea03dd5bafaafc186b0be88bad170e64de and integrated revision 0b76068c94228f9cbabeb377d3e559813e8671cd were built separately. [Review](https://github.com/proyvind/psyco/pull/40#pullrequestreview-6520896633) was a comment from the author account. [CI](https://github.com/proyvind/psyco/actions/runs/52099172640) passed source, x86-64 and AArch64 packaging. Each PGO build passed 69 tests, 245,760 differential results, 1,764 additional arithmetic comparisons, 1,372 predicate checks, 16,000 proxy lifetime checks, 32 receiver chains and 514 profiled or traced calls.

## First result in a fresh process

The clock starts before importing Psyco and ends after the first correct proxied result. These runs use CPython 3.15.3 with -S. Each row gives the median time for each integrated build and the median of per-round base/test ratios. Below 1 means slower. The candidate column uses separate pairs.

| Expression | Base ms | Merged ms | Paired | Ratio MAD | Faster | Candidate paired |
|---|---:|---:|---:|---:|---:|---:|
| `x*y` | 6.66325 | 1.77102 | 3.900× | 0.604 | 20/20 | 3.325× |
| `x*y+1` | 6.75861 | 6.72426 | 1.029× | 0.159 | 12/20 | 0.986× |
| `x+y` | 6.37975 | 1.88555 | 3.328× | 0.284 | 20/20 | 3.590× |
| `x-y` | 6.29516 | 2.03852 | 3.442× | 0.619 | 19/20 | 3.493× |
| `x/y` | 6.86003 | 2.08245 | 3.340× | 0.595 | 20/20 | 3.389× |
| `y-x` | 6.67569 | 6.08206 | 1.046× | 0.146 | 11/20 | 0.994× |

The independent 25-round series tests 9 divided by 2 and verifies proxy metadata. Times are nanoseconds. Each configuration is compared with the immediately preceding integrated build.

| Build | First proxy | Warm creation | First result | Paired | Faster |
|---|---:|---:|---:|---:|---:|
| Tested PGO | 414473 | 1505.98 | 1765662 | 3.777× | 25/25 |
| Integrated devel PGO | 441329 | 1503.42 | 6575531 | 1.000× | – |
| Psyco3 PyPI 3.15 | 4624738 | 2046.94 | 8248501 | 0.809× | 4/25 |
| Previous integrated PGO | 484503 | 1536.51 | 6629063 | 1.009× | 14/25 |

### Cross-runtime startup series

Normal site initialization. Bare startup measures process wall time including exit. Other columns measure time inside the worker. The ratio expression includes function definition, required accelerator imports, proxy creation or JIT setup and the checked result. Loop sums 1 through 1000. Times in milliseconds. Startup, JSON import, accelerator import and loop use five rounds. Division uses seven separate rounds. The Numba row includes JIT compilation for first results. Startup and JSON there use the host interpreter. Cython and Nuitka lack a separately built cold kernel. A dash means no accelerator import.

| Engine | Startup | JSON | Import | Loop | Division | Division rank in class | Engine time ÷ merged time |
|---|---:|---:|---:|---:|---:|---:|---:|
| CPython 3.15 JIT | 63.002236 | 29.259654 | – | 0.034602 | 0.005015 | 1 | 0.000401× |
| CPython 3.14 | 51.304833 | 31.540665 | – | 0.047093 | 0.005335 | 2 | 0.000427× |
| CPython 3.15 | 54.839173 | 23.387332 | – | 0.044994 | 0.005369 | 3 | 0.000429× |
| PyPy 8.1.1 | 127.053264 | 101.730888 | – | 0.156958 | 0.015949 | 4 | 0.001275× |
| GraalPy Oracle Native 25.6.5.1 | 394.127916 | 528.749051 | – | 0.111483 | 0.029848 | 5 | 0.002386× |
| Jython 2.7.5 | 11533.819637 | 1463.039811 | – | 11.903958 | 3.922953 | 6 | 0.313643× |
| Candidate PGO | 68.105952 | 32.098302 | 2.764487 | 22.159788 | 10.565598 | 7 | 0.844727× |
| Tested PGO | 54.269568 | 37.757964 | 3.367634 | 18.744307 | 12.507712 | 8 | 1.000000× |
| Integrated devel PGO | 55.414314 | 32.774443 | 3.833594 | 32.489486 | 28.158079 | 9 | 2.251257× |
| Previous integrated PGO | 54.124139 | 26.123366 | 2.397779 | 25.939251 | 30.769486 | 10 | 2.460041× |
| Psyco3 PyPI 3.15 | 62.39056 | 29.519282 | 4.07991 | 33.934199 | 36.214215 | 11 | 2.895351× |
| CinderX | 78.374444 | 36.898017 | 81.59069 | 74.53888 | 91.289361 | 12 | 7.298646× |
| Numba (compiler) | 53.855643 | 37.230348 | – | 8744.61473 | 9111.687937 | 1 | 728.485588× |

## Common workloads

Three rounds, times in microseconds per operation. Rank is among interpreters. The final columns are paired speedups over the base in independent interleaved repeats. Inspect the samples and paired runs before interpreting small differences.

| Case | Base | Merged | CPython | Jython | GraalPy Native | Rank | vs CPython | vs base | Head 13 pairs | Post 13 pairs | Post 11 focused pairs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| average-1000 | 23.9607 | 23.0925 | 22.6546 | 76.0070 | 39.4932 | 5 | 0.981× | 1.038× | 1.025× | 1.000× | 1.045× |
| bitmix | 8.4666 | 8.8869 | 102.1861 | 325.6294 | 698.6300 | 4 | 11.499× | 0.953× | 0.979× | 1.077× | – |
| collections | 60.0681 | 64.3131 | 66.0513 | 916.7111 | 363.3565 | 7 | 1.027× | 0.934× | 1.006× | 0.965× | 0.997× |
| float-locals | 0.0990 | 0.1022 | 0.0830 | 1.7961 | 0.1776 | 7 | 0.812× | 0.969× | 0.962× | 0.979× | – |
| float-loop | 34.9816 | 35.5425 | 38.1600 | 122.5832 | 10.0929 | 6 | 1.074× | 0.984× | 0.978× | 0.961× | – |
| keyword-dispatch-varying | 0.2640 | 0.2167 | 0.2422 | 0.7603 | 4.3672 | 4 | 1.117× | 1.218× | 1.050× | 0.959× | 1.045× |
| negative-divisor-mixed-varying | 0.0931 | 0.0927 | 0.0865 | 0.2655 | 0.1354 | 6 | 0.933× | 1.005× | 0.987× | 0.960× | – |
| objects | 170.7861 | 173.3710 | 95.0168 | 858.7583 | 552.7705 | 8 | 0.548× | 0.985× | 1.013× | 1.053× | 0.979× |
| recursion | 33.5946 | 33.0005 | 18.5729 | 125.6329 | 6.8504 | 8 | 0.563× | 1.018× | 0.954× | 1.161× | – |
| richards | 19927.9730 | 16524.9170 | 33955.6720 | 150036.0330 | 141368.7900 | 4 | 2.055× | 1.206× | 0.974× | 1.023× | – |
| small-ratio | 0.0749 | 0.0777 | 0.0460 | 0.2383 | 0.4780 | 8 | 0.592× | 0.963× | 1.036× | 0.997× | – |
| text | 124.8293 | 121.1073 | 167.1778 | 435.2678 | 1131.0915 | 4 | 1.380× | 1.031× | 0.976× | 0.986× | – |
| threaded-queue | 2463.9180 | 2705.4200 | 1736.8460 | 28090.9910 | 17075.3500 | 8 | 0.642× | 0.911× | 0.940× | 0.993× | – |

### Shared geometric means

Relative to stock CPython 3.15.3. The first two columns cover all 13 interpreter workloads. Specialized compilers are listed separately with their own supported subsets, which differ in size. The JSON has per-workload ranks, first-call measurements, CPU time, dispersion and raw resources.

| Engine | Candidate grid | Merge grid | Cases |
|---|---:|---:|---:|
| PyPy 8.1.1 | 7.769× | 7.921× | 13 |
| CPython 3.15 JIT | 1.518× | 1.444× | 13 |
| CinderX | 1.350× | 1.310× | 13 |
| Psyco3 earlier (562192b6) | 1.154× | 1.119× | 13 |
| Psyco3 tested revision | 1.157× | 1.101× | 13 |
| Psyco3 base (a3fe68c3) | 1.116× | 1.087× | 13 |
| Psyco3 PyPI 3.15 | 1.133× | 1.078× | 13 |
| CPython 3.14 | 1.055× | 1.027× | 13 |
| CPython 3.15 | 1.000× | 1.000× | 13 |
| GraalPy Oracle Native 25.6.5.1 | 0.347× | 0.299× | 13 |
| Jython 2.7.5 | 0.175× | 0.177× | 13 |
| Numba (compiler) | 4.221× | 3.858× | 7 |
| Cython (compiler) | 1.223× | 1.241× | 12 |
| Nuitka (compiler) | 1.013× | 0.984× | 12 |

Jython 2.7.5 standalone ran on OpenJDK 21.0.13.1, -XX:ActiveProcessorCount=1 -Xmx1g -Dpython.cachedir.skip=true. A full JDK was unavailable. Python 2.7 uses explicit true division. Python 3-only cases are unsupported. GraalPy is the Oracle Native build, not a JVM result.

| Jython grid | Cold process s | Sampled broad peak KiB | Thread peak KiB |
|---|---:|---:|---:|
| Candidate | 3.5005 | 207576 | 201892 |
| Integrated | 3.6419 | 208352 | 207712 |

## Reproduction and evidence

Measured on INTEL(R) XEON(R) PLATINUM 8573C on 27 December 2026, Europe/Oslo. Controls and main grid have distinct affinities. Shared host contention limits precision. Timings below refer to measurement end.

| Group | Candidate | Integrated |
|---|---|---|
| cold | 2026-12-27T12:05:50+01:00 | 2026-12-27T12:11:53+01:00 |
| binary-first | 2026-12-27T12:07:11+01:00 | 2026-12-27T12:12:00+01:00 |
| broad | 2026-12-27T12:07:43+01:00 | 2026-12-27T12:13:46+01:00 |
| thread | 2026-12-27T12:06:16+01:00 | 2026-12-27T12:12:19+01:00 |
| warm | 2026-12-27T12:07:51+01:00 | 2026-12-27T12:12:46+01:00 |
| thread-repeat | 2026-12-27T12:07:53+01:00 | 2026-12-27T12:12:50+01:00 |
| confirm | 2026-12-27T12:08:43+01:00 | 2026-12-27T12:13:20+01:00 |
| start | 2026-12-27T12:17:18+01:00 | 2026-12-27T12:17:18+01:00 |
| ratio | 2026-12-27T12:16:03+01:00 | 2026-12-27T12:16:03+01:00 |

Rebuild each SHA with CC=gcc and PSYCO_PGO=1 on CPython 3.15.3. See [instructions](../README.md) for the common runner and [build details](2026-12-27-cold-binary-environment.json) for the host and CPU affinities. Restore the paths in each configuration and set PYTHONPATH to the competition directory for the driver. Use a fresh output directory per series.

1. Run frame_proxy/measure.py with the cold configuration and --cpu 2. In a separate run invoke frame_proxy/binary_first.py with the directory containing cold-engines.json. Use the tested installation for frame_proxy/binary_oracle.py and check_bound_trace.py.
2. Use cold.py with ratio-engines.json from the integrated summary for both stages together. Run --ratio-only --rounds 7 --cpu 6 --timeout 55 and separately --rounds 5 --cpu 7 --timeout 55. The shared startup timestamps appear in both columns. Tested PGO in this combined series is the merged build.
3. Use run.py on the listed twelve non-thread workloads with the broad configuration and --rounds 3 --cpu 0. Set PSYCO_BENCHMARK_VARYING=1, PSYCO_BENCHMARK_NEGATIVE_DIVISOR=1, PSYCO_BENCHMARK_WARM_SECONDS=0.12 and PSYCO_BENCHMARK_WARM_BATCHES=32. Five batches follow warmup. Run thread_queue.py separately with thread-engines.json, --cpu 1 --rounds 3 --timeout 95, eight warmups and seven samples.
4. Repeat the twelve cases on CPU 4 and the queue on CPU 1 with warm-engines.json for 13 rounds. Use 0.08 seconds and 24 batches for the non-threaded cases. Use the same parameters on CPU 4 for 11 rounds of average-1000, keyword-dispatch-varying, collections and objects with confirm-engines.json. Confirmatory results are stored under crossover_controls.
5. The historical [pyperformance inventory](2026-12-27-weak-keys.md) is separate from these measurements. No new full-suite coverage is inferred. Cinex was unidentified. GraalPy JVM was unavailable. Compiled artifacts were reused and compiler times were not remeasured. Per-workload allocation counts were not collected in this series.

- [Startup summaries and samples](2026-12-27-cold-binary-startup.json)
- [Candidate summary](2026-12-27-cold-binary-head.json) and [raw samples](2026-12-27-cold-binary-head.json.gz)
- [Integrated summary](2026-12-27-cold-binary-post.json) and [raw samples](2026-12-27-cold-binary-post.json.gz)


## pyperformance 1.14.0

Eight of 97 manifest entries were run on these revisions. The fixed-loop worker selects task 0, one warmup and three samples for each of three rounds. It validates worker completion and benchmark identity. Numeric equivalence was checked separately in the proxy and common grids. Python 2.7 does not support this suite. GraalPy was only run on the common grid and cold probes. Compiler-specific ports were excluded.

Use suite.py with the embedded config, --cpu 3 --rounds 3 --loops 1 --task 0 --timeout 55 and --dependencies pointing to the installed pyperformance dependencies. Select the eight workloads listed below.

Finished 2026-12-27T12:14:34+01:00. Medians in microseconds. The final three columns show the paired speedup over the base, count of faster pairs and paired speedup over stock CPython 3.15.3.

| Case | Base | Merged | CPython | Rank | Paired | Faster | vs CPython |
|---|---:|---:|---:|---:|---:|---:|---:|
| float | 83656.051 | 74372.222 | 63492.611 | 6 | 1.132× | 2/3 | 0.769× |
| json_loads | 18.9073 | 19.0343 | 17.9821 | 6 | 1.005× | 2/3 | 1.035× |
| logging | 5.7244 | 5.4031 | 4.6965 | 4 | 1.059× | 2/3 | 0.878× |
| pickle | 7.9174 | 7.7561 | 7.7428 | 5 | 1.001× | 2/3 | 0.999× |
| richards | 27576.063 | 28854.537 | 38079.587 | 7 | 0.963× | 1/3 | 1.404× |
| richards_super | 41711.362 | 40870.582 | 39765.81 | 6 | 1.005× | 2/3 | 0.988× |
| sqlite_synth | 130.166 | 113.145 | 83.133 | 5 | 1.150× | 2/3 | 1.006× |
| unpickle | 9.6606 | 10.3082 | 11.5965 | 5 | 0.956× | 1/3 | 1.106× |

[All timings, ranks, geomeans, dispersion, CPU and memory](2026-12-27-cold-binary-suite.json.gz)

## Richards follow-up

Repeat suite.py with --rounds 11 for the two Richards workers alone on CPU 3 using richards-config.json. Other parameters are unchanged. This isolates the uncertain three-round results.

Finished 2026-12-27T12:15:59+01:00. Medians in microseconds. The final three columns show the paired speedup over the base, count of faster pairs and paired speedup over stock CPython 3.15.3.

| Case | Base | Merged | CPython | Rank | Paired | Faster | vs CPython |
|---|---:|---:|---:|---:|---:|---:|---:|
| richards | 29154.552 | 26934.649 | 37507.279 | 2 | 1.069× | 9/11 | 1.435× |
| richards_super | 41679.819 | 40445.074 | 42547.632 | 3 | 1.031× | 6/11 | 1.067× |

[All timings, ranks, geomeans, dispersion, CPU and memory](2026-12-27-cold-binary-richards.json.gz)

## Additional warm controls

The fast path changes first-call compilation. Three-round results suggested leads on keyword dispatch, but the 11-round checks did not confirm them. This additional 17-round check includes both builds, base, CinderX, CPython with and without JIT and Cython. Use run.py on CPU 4, 0.10 seconds and 32 warmup batches. See the embedded config for each engine.

Finished 2026-12-27T12:15:30+01:00. Medians in microseconds. The final three columns show the paired speedup over the base, count of faster pairs and paired speedup over stock CPython 3.15.3.

| Case | Base | Merged | CPython | Rank | Paired | Faster | vs CPython |
|---|---:|---:|---:|---:|---:|---:|---:|
| collections | 70.2681 | 71.6729 | 69.5447 | 5 | 1.037× | 10/17 | 0.930× |
| float-loop | 41.7288 | 41.4463 | 40.348 | 5 | 0.989× | 7/17 | 0.934× |
| keyword-dispatch-varying | 0.254 | 0.2524 | 0.2581 | 4 | 0.925× | 7/17 | 0.985× |
| negative-divisor-mixed-varying | 0.0979 | 0.1046 | 0.0787 | 6 | 0.937× | 7/17 | 0.730× |
| richards | 20642.012 | 22344.726 | 38703.129 | 5 | 0.959× | 6/17 | 1.856× |
| text | 147.119 | 142.7718 | 149.588 | 1 | 1.063× | 10/17 | 1.075× |

[All timings, ranks, geomeans, dispersion, CPU and memory](2026-12-27-cold-binary-recheck.json.gz)

## Same-extension control

Use the prior integrated package and replace only fields.py with its integrated PR #40 version. Verify the native library byte for byte. Use run.py on CPU 4 with 25 rounds, 0.12 seconds and 32 warmup batches. The results below use the separately rebuilt merge. The same-extension ratios compare the overlay with the prior integrated package.

| Workload | Same-extension paired | Faster |
|---|---:|---:|
| float-loop | 0.997× | 12/25 |
| keyword-dispatch-varying | 1.015× | 14/25 |
| negative-divisor-mixed-varying | 1.006× | 13/25 |
| richards | 1.054× | 16/25 |

Finished 2026-12-27T12:17:01+01:00. Medians in microseconds. The final three columns show the paired speedup over the base, count of faster pairs and paired speedup over stock CPython 3.15.3.

| Case | Base | Merged | CPython | Rank | Paired | Faster | vs CPython |
|---|---:|---:|---:|---:|---:|---:|---:|
| float-loop | 40.9155 | 40.2822 | 39.7507 | 3 | 1.003× | 13/25 | 0.998× |
| keyword-dispatch-varying | 0.2656 | 0.254 | 0.2429 | 2 | 0.951× | 12/25 | 0.905× |
| negative-divisor-mixed-varying | 0.1005 | 0.0971 | 0.0794 | 2 | 1.022× | 16/25 | 0.836× |
| richards | 20545.089 | 20219.502 | 39059.161 | 2 | 0.999× | 12/25 | 1.849× |

[All timings, ranks, geomeans, dispersion, CPU and memory](2026-12-27-cold-binary-isolated.json.gz)

## Interpretation

The repeatable improvement is the first result for exact two-load arithmetic on Psyco3. The bare CPython first ratio still finishes sooner. The time from before accelerator import differs from total process time, particularly for the JVM. Shared CPU and memory pressure varied over the run. Use the raw ranges when comparing small differences.

In the 25-round warm check, keyword dispatch measured 0.951× versus the preceding build, faster in 12 pairs. Reusing the same extension gave 1.015×. This should remain under observation. The common Richards kernel was near parity with the base at 0.999×. The 11-round pyperformance Richards worker favored the merge in 9 pairs and both revisions beat ordinary CPython in all 11. The Richards Super result was close at 6 of 11 versus the base. No new reproducible competitive win was established. The package version remains 1.7.0a7 on PyPI.
