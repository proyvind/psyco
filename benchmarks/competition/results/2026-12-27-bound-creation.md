# Bound method proxy creation

PR [#39](https://github.com/proyvind/psyco/pull/39) changed only the frame adapter and regression tests. The tested head was `3664304104f29e5056ac3926845f0792133fcb00`. The merge `a3fe68c3f76c83a338d870fe7165037e62983971` was fetched and rebuilt separately. Both trees matched the tested trial merge. [Review](https://github.com/proyvind/psyco/pull/39#pullrequestreview-6520861688) was a coordinator comment from the author account.

## Psyco-specific operations

Times are medians across fresh processes. Speedups are medians of paired old time divided by tested time. The same-binary control replaces only frame.py on the baseline. It uses the identical native extension verified by SHA-256.

| Operation | Base ns | Merged ns | Paired | Faster | Candidate paired | Same binary paired, post |
|---|---:|---:|---:|---:|---:|---:|
| creation-7 method | 2917.86 | 2770.51 | 1.082× | 24/32 | 1.081× | 1.050× |
| creation-7 function | 2413.88 | 2388.37 | 1.037× | 21/32 | 1.053× | 1.011× |
| unproxy function | 178.38 | 164.35 | 1.080× | 14/24 | 0.982× | 1.019× |
| unproxy method | 289.93 | 278.21 | 1.042× | 17/24 | 0.995× | 0.979× |
| cold first_proxy_ns | 439821 | 420134 | 1.045× | 13/25 | 0.992× | 1.031× |
| cold warm_creation_ns | 1565.22 | 1543.88 | 1.037× | 16/25 | 1.067× | 1.042× |
| cold first_result_since_before_import_ns | 6692909 | 7223819 | 0.919× | 11/25 | 1.001× | 0.948× |

The creation test constructs one proxy per operation. The unproxy test recovers an original. Neither measures steady-state execution of the returned method. The cold test measures creation separately and starts the first-result timer before importing Psyco.

The PGO builds passed 67 regression tests, 245,760 arithmetic comparisons, 1,372 predicates, 16,000 proxy lifecycle checks, 32 nested receiver chains and 514 calls under profiling or tracing. The free-threaded candidate passed 39 portable tests. Five retained-allocation probes per configuration used 2,048 live proxies.

| Configuration | Net Python blocks | Net bytes | Sampled peak KiB |
|---|---:|---:|---:|
| Integrated devel PGO | 18448 | 1803304 | 19876 |
| Psyco3 PyPI 3.15 | 18449 | 1803368 | 20120 |
| Same-binary overlay | 18448 | 1803304 | 19992 |
| Tested PGO | 18448 | 1803304 | 19860 |

## Repeat controls

In 80 alternating pairs per case on a single native extension, bound creation gave 1.064× before integration and 1.002× afterwards. An additional candidate repeat on CPU 3 gave 1.061×. Ordinary functions showed much less evidence of change. Shared-host noise was high.

The second Jython thread trial on the candidate exceeded 20 seconds. The identical command on CPU 6 finished in 20.585 seconds with a 65 second limit and the correct 1024 items and checksum 523776. The raw archive preserves the first attempt under thread-original. The replacement has retry_attempt=2. Integrated trials used a 65 second limit.

Short-grid leads are exploratory. Eleven additional rounds tested possible crossovers on small-ratio, float-loop, collections and Richards. The candidate failed to establish a new reproducible competitor win. The JSON includes each paired comparison under crossover_controls. Threaded queue went from 0.688× on three candidate pairs to 1.009× on 21. Ratios below one are regressions in that sample.

## Common workloads

The table shows microseconds per operation from three rounds. Rank counts interpreters in this grid. The last columns are fresh paired controls against the base, separate from the grid. A dash means that workload was outside that repeat.

| Case | Base | Merged | CPython | Jython | GraalPy Native | Rank | vs CPython | vs base | 9 pairs or 21 thread pairs | 20 pairs | 15 focused pairs | 21 warm pairs | 11 confirmation pairs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| average-1000 | 30.6186 | 49.0251 | 47.9510 | 83.8938 | 44.4445 | 9 | 0.978× | 0.625× | 0.971× | 0.955× | – | 0.983× | – |
| bitmix | 10.8436 | 14.2277 | 226.4137 | 491.7118 | 850.4172 | 5 | 15.914× | 0.762× | 1.053× | 1.063× | – | – | – |
| collections | 63.5864 | 63.8466 | 119.1965 | 1207.5884 | 841.8462 | 2 | 1.867× | 0.996× | 0.970× | – | – | 0.931× | 0.896× |
| float-locals | 0.1366 | 0.1235 | 0.1881 | 2.4750 | 0.5438 | 5 | 1.522× | 1.106× | 0.986× | – | – | 0.963× | – |
| float-loop | 42.3606 | 43.8841 | 70.4738 | 24.5848 | 11.1703 | 9 | 1.606× | 0.965× | 0.975× | 1.047× | 0.974× | – | 1.076× |
| keyword-dispatch-varying | 0.4687 | 0.2723 | 0.3637 | 1.9377 | 9.3526 | 4 | 1.336× | 1.722× | 0.977× | 0.921× | 1.031× | – | – |
| negative-divisor-mixed-varying | 0.1426 | 0.1148 | 0.0761 | 0.5825 | 0.1445 | 6 | 0.663× | 1.242× | 1.013× | 0.987× | – | 0.966× | – |
| objects | 190.7842 | 188.9129 | 206.3827 | 1405.6984 | 190.8653 | 5 | 1.092× | 1.010× | 0.972× | – | – | – | – |
| recursion | 38.6311 | 38.8896 | 38.6495 | 182.0280 | 322.4963 | 7 | 0.994× | 0.993× | 1.057× | – | – | – | – |
| richards | 20186.4640 | 21304.7600 | 61391.9970 | 151386.4910 | 143887.4570 | 5 | 2.882× | 0.948× | 1.089× | 0.979× | – | 0.995× | 0.941× |
| small-ratio | 0.1092 | 0.1013 | 0.0773 | 0.6601 | 0.5096 | 8 | 0.763× | 1.077× | 1.051× | – | – | – | 0.952× |
| text | 145.1942 | 142.5304 | 247.7858 | 834.8614 | 2376.1358 | 2 | 1.738× | 1.019× | 1.031× | – | – | – | – |
| threaded-queue | 4119.9130 | 4019.6750 | 4396.3910 | 45172.6450 | 69202.8400 | 4 | 1.094× | 1.025× | 0.961× | – | – | – | – |

### Shared geometric means

Relative to stock CPython 3.15.3. The first two columns cover all 13 interpreter workloads. Specialized compilers are listed separately with their own supported subsets, which differ in size. The JSON has per-workload ranks, first-call measurements, CPU time, dispersion and raw resources.

| Engine | Candidate grid | Merge grid | Cases |
|---|---:|---:|---:|
| PyPy 8.1.1 | 7.495× | 9.667× | 13 |
| CinderX | 1.439× | 2.282× | 13 |
| Psyco3 earlier (2eb5dea6) | 1.119× | 1.737× | 13 |
| Psyco3 tested revision | 1.158× | 1.545× | 13 |
| Psyco3 PyPI 3.15 | 1.125× | 1.528× | 13 |
| Psyco3 base (562192b6) | 1.148× | 1.528× | 13 |
| CPython 3.15 JIT | 1.214× | 1.291× | 13 |
| CPython 3.15 | 1.000× | 1.000× | 13 |
| CPython 3.14 | 0.561× | 0.892× | 13 |
| GraalPy Oracle Native 25.6.5.1 | 0.292× | 0.290× | 13 |
| Jython 2.7.5 | 0.105× | 0.233× | 13 |
| Numba (compiler) | 3.486× | 4.170× | 7 |
| Nuitka (compiler) | 0.942× | 1.480× | 12 |
| Cython (compiler) | 1.206× | 1.193× | 12 |

Jython 2.7.5 standalone ran on OpenJDK 21.0.13.1, -XX:ActiveProcessorCount=1 -Xmx1g -Dpython.cachedir.skip=true. A full JDK was unavailable. Python 2.7 uses explicit true division. Python 3-only cases are unsupported. GraalPy is the Oracle Native build, not a JVM result.

| Jython grid | Cold process s | Sampled broad peak KiB | Thread peak KiB |
|---|---:|---:|---:|
| Candidate | 4.6005 | 204712 | 198160 |
| Integrated | 5.8473 | 204436 | 197256 |

## Reproduction and evidence

Measured on INTEL(R) XEON(R) PLATINUM 8573C on 27 December 2026, Europe/Oslo. Controls and main grid have distinct affinities. Shared host contention limits precision. Timings below refer to measurement end.

| Group | Candidate | Integrated |
|---|---|---|
| creation-7 | 2026-12-27T11:59:11+01:00 | 2026-12-27T12:04:30+01:00 |
| cold | 2026-12-27T11:59:37+01:00 | 2026-12-27T12:05:00+01:00 |
| unproxy | 2026-12-27T11:59:29+01:00 | 2026-12-27T12:04:53+01:00 |
| broad | 2026-12-27T12:02:01+01:00 | 2026-12-27T12:07:29+01:00 |
| thread | 2026-12-27T12:01:28+01:00 | 2026-12-27T12:08:40+01:00 |
| balanced | 2026-12-27T12:01:44+01:00 | 2026-12-27T12:07:25+01:00 |
| focused | 2026-12-27T12:02:14+01:00 | 2026-12-27T12:07:56+01:00 |
| repeat | 2026-12-27T12:01:06+01:00 | 2026-12-27T12:06:17+01:00 |
| warm | 2026-12-27T12:02:09+01:00 | 2026-12-27T12:07:04+01:00 |
| thread-repeat | 2026-12-27T12:02:35+01:00 | 2026-12-27T12:08:09+01:00 |
| confirm | 2026-12-27T12:02:59+01:00 | 2026-12-27T12:08:40+01:00 |
| same_process | 2026-12-27T12:00:27+01:00 | 2026-12-27T12:05:13+01:00 |
| memory | 2026-12-27T11:58:57+01:00 | 2026-12-27T12:05:10+01:00 |

Use the [competition instructions](../README.md) and restore the paths in the configs from the summary JSON. Use the CPython 3.15.3 interpreter, PYTHONPATH=. from benchmarks/competition and fresh output paths. Rebuild with CC=gcc PSYCO_PGO=1 for the two exact revisions. The baseline was the previous installed PGO build.

1. Run frame_proxy/create.py with the directory containing cold-engines.json and CPU 7. Use 32 rotated and reversed rounds, 1500 warmups and seven batches of 4000 per case. Run same_process.py with the tested frame.py path and a fresh output file on the base installation. Use check_bound_trace.py for proxy trace checks.
2. Run `python frame_proxy/unproxy.py cold-engines.json unproxy.jsonl 5` for 24 rotating, order-reversed rounds with 10,000 warmups and seven batches of 30,000 per operation. Run `frame_proxy/check_receivers.py` with each build. Use frame_proxy/measure.py for 25 cold rounds and memory.py for five probes.
3. Use run.py and the broad config with all listed workloads except threaded-queue, PSYCO_BENCHMARK_VARYING=1 and PSYCO_BENCHMARK_NEGATIVE_DIVISOR=1. Use PSYCO_BENCHMARK_WARM_SECONDS=0.12 and PSYCO_BENCHMARK_WARM_BATCHES=32 with five timed batches and three rounds. The nine-round controls use 0.08 and 24. Use thread_queue.py separately with 8 warmups and 7 samples. Repeat for 21 rounds with the repeat config. The warm config uses 21 rounds on five workloads with 0.12 seconds and 32 batches. Confirm uses 11 rounds on four workloads with 0.07 seconds and 24 batches. See raw data for workload IDs.
4. Use frame_proxy/paired.py with controls-engines.json and "Tested PGO" on CPU 6, first in balanced mode and then with --focused. All result checks must pass. Speedups below 1 indicate a slowdown. Native compilation of the reused compiler artifacts was not remeasured. Cinex was not identified. The full pyperformance suite was not rerun. Historical coverage remains [documented separately](2026-12-27-weak-keys.md).

- [Environment and build sizes](2026-12-27-bound-creation-environment.json)
- [Candidate summary](2026-12-27-bound-creation-head.json) and [raw samples](2026-12-27-bound-creation-head.json.gz)
- [Integrated summary](2026-12-27-bound-creation-post.json) and [raw samples](2026-12-27-bound-creation-post.json.gz)
