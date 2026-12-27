# Mako and Dask coverage follow-up

Measured 2026-12-27T07:05:47+01:00 on Linux 6.18.64 x86_64, AMD EPYC 9V74 80-Core Processor, CPU 6.
Candidate is PR #34's clean merge preview, commit `4aa715cd55c481e73b7c039b4160276a82535276`. Integrated devel is `4d42329c7fca30d2252cf942de7f4f01f4123214`. Previous integrated and published baselines are identified in the raw data.

Mako uses the unmodified pyperformance 1.14.0 worker and Mako 1.1.6. The worker deliberately disables MarkupSafe and this Mako version supports its fallback. This dependency pin applies only to the fixed benchmark templates.

Dask uses a local TCP scheduler and worker on loopback with ephemeral ports and the original task graph. It is reported as a separate adapted workload. The original Dask manifest configuration and concurrent_imap remain uncovered.

An untimed oracle verified identical rendered Mako output and the complete Dask result sequence across the compatible measured engines. Ranking below requires two successful workers and verified output. Worker startup and setup contribute to CPU time and peak RSS. Timings use one loop, one warmup and three values per fresh worker. The short grid does not establish stable JIT throughput or a release win.

## Mako

| Rank | Engine | Workers | Median (ms) | MAD (ms) | vs. CPython |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | CPython 3.15 JIT | 3/3 | 7.798 | 0.323 | 1.260× |
| 2 | PyPy 8.1.1 | 3/3 | 9.560 | 2.408 | 1.028× |
| 3 | CPython 3.15 | 3/3 | 9.827 | 0.248 | 1.000× |
| 4 | Psyco3 PyPI 3.15 | 3/3 | 10.296 | 0.428 | 0.954× |
| 5 | Psyco3 previous 3.15 | 3/3 | 10.743 | 0.774 | 0.915× |
| 6 | Psyco3 candidate 3.15 | 3/3 | 11.169 | 0.651 | 0.880× |
| 7 | Psyco3 prior integrated 3.15 | 3/3 | 11.241 | 0.379 | 0.874× |
| 8 | CinderX | 3/3 | 39.311 | 6.472 | 0.250× |
| 9 | GraalPy Oracle Native 25.6.5.1 | 3/3 | 94.726 | 9.292 | 0.104× |

## Dask, local TCP

| Rank | Engine | Workers | Median (ms) | MAD (ms) | vs. CPython |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | CPython 3.15 | 3/3 | 3247.229 | 20.024 | 1.000× |
| 2 | Psyco3 PyPI 3.15 | 3/3 | 3250.594 | 31.291 | 0.999× |
| 3 | CPython 3.15 JIT | 3/3 | 3256.897 | 48.716 | 0.997× |
| 4 | Psyco3 previous 3.15 | 3/3 | 3277.952 | 27.891 | 0.991× |
| 5 | Psyco3 prior integrated 3.15 | 3/3 | 3320.223 | 38.102 | 0.978× |
| 6 | Psyco3 candidate 3.15 | 3/3 | 3357.458 | 52.247 | 0.967× |
| — | CinderX | 0/3 | — | — | — |
| — | GraalPy Oracle Native 25.6.5.1 | 0/3 | — | — | — |
| — | PyPy 8.1.1 | 0/3 | — | — | — |

CinderX worker failures included per-worker wall timeout.

GraalPy Oracle Native 25.6.5.1 worker failures included psutil Linux native extension could not be imported.

PyPy 8.1.1 worker failures included Dask dependency expects an unavailable Pickler.dispatch API.

## Same-engine comparisons

- In Mako, candidate speedup versus devel was 1.015× over 3 rounds (geometric mean of 1.007×, 0.799×, 1.300×).
- In local Dask, candidate speedup versus devel was 0.983× over 3 rounds (geometric mean of 0.976×, 0.989×, 0.982×).

Canonical historical manifest coverage is 95/97. The adapted Dask run is additional. See the baseline matrix for the other workloads, stand-alone Jython runs and their measurement dates. No aggregate winner is assigned from this follow-up. Allocation counts and compiler adaptation times were not measured here.

## Reproduction

Install the recorded dependencies into separate targets. Prepend the Mako 1.1.6 target for Mako. Stage the Dask loopback variant with `python benchmarks/competition/manifest_compat.py stage-dask OUTPUT_DIR` and prepend OUTPUT_DIR for Dask. Use one JSON configuration from the raw data per workload, with `$BENCH_ROOT` expanded to the experiment root.

`python benchmarks/competition/suite.py CONFIG.json OUTPUT.jsonl --dependencies PY_PERFORMANCE_TARGET --cpu 6 --rounds 3 --timeout TIMEOUT --workloads WORKLOAD`

Use `manifest_compat.py WORKLOAD MODE` with the same interpreter, mode, JIT flag and dependency paths for the untimed output check.

- [Raw worker values, resource use, output checks and configurations](2026-12-27-pr34-manifest-followup.json)
- [Baseline competition matrix and historical coverage](2026-12-27-25f2c7d-report.md)
