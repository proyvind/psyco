# Richards guarded index follow-up

Measured 2026-12-27T08:09:58+01:00 on Linux x86-64. Candidate `fc423ee25d59b5d1e2e83cc45c62ded7b87c5d43` and integrated devel `a678a356f3c859b4a77538da4e48ae43d5db77d3` are CPython 3.15.3 PGO builds.

| Engine | Cold lookup with setup (ms) | First call (ms) | Imported dis |
| --- | ---: | ---: | ---: |
| CPython 3.15 | 0.0012 | 0.0005 | 0/25 |
| CPython 3.15 JIT | 0.0013 | 0.0005 | 0/25 |
| Candidate PGO | 3.0436 | 0.5975 | 0/25 |
| Integrated devel PGO | 4.4633 | 1.9859 | 25/25 |
| Psyco3 PyPI 3.15 | 4.5882 | 2.1908 | 25/25 |
| Same-binary overlay | 2.9807 | 0.5477 | 0/25 |

Cold candidate versus devel was 1.431× (24/25 faster). Same compiled binary with the Python change was 1.504× (25/25 faster). Warm whole-workload paired ratios were 1.077× (5/7 faster) and 1.052× (4/7 faster), respectively. These runs support a cold frontend improvement. The warmed numbers do not establish a new competition win.

The fresh competition grid covers Richards, small ratio, bit mixing, a float loop, keyword dispatch and mixed arithmetic with a negative divisor. The CSV contains per-engine results, ranks within each engine class, medians and dispersion. The metadata contains geomeans, startup, CPU time and process RSS. The historical matrix retains other workloads and 95/97 canonical manifest coverage. Jython 2.7.5 and GraalPy are included in the portable grid. Numba results cover its supported kernels.

- [Matrix and ranks](2026-12-27-guarded-index.csv)
- [Versions, flags, paired ratios and resource summaries](2026-12-27-guarded-index.json)
- [Raw interleaved measurements](2026-12-27-guarded-index-raw.json.gz)
- [Cold lookup runner](../guarded_index_grid.py) and [worker](../guarded_index_cold.py)
- [Historical coverage and prior manifest follow-up](2026-12-27-pr34-manifest-followup.md)
