# CPython 3.15 frame proxy creation

Measured 2026-12-27T09:12:09+01:00 on Linux 6.18.64 x86_64. Previous commit: `99ca0afbcf56b4f345f69309504bd756e7d8056f`. Measured change: `3a3af45f83b8b00b5c182f17c53fbd9a7727c73d`.
Standalone warmed Richards paired ratios versus devel were 0.993× for the candidate and 0.996× with the same native binary. The explicit frame proxy module remained unloaded in the standalone workload.

Integrated repeat controls reported these median paired ratios over nine runs: float-loop 1.033×, keyword-dispatch-varying 0.994×, negative-divisor-mixed-varying 1.004×, richards 1.015×.


| Metric | Previous | Tested | Median paired speedup | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| First proxy creation | 4.106 ms | 1.995 ms | 2.021× | 25/25 |
| Import plus first useful result | 7.161 ms | 5.958 ms | 1.193× | 25/25 |
| Warm proxy creation | 1.781 µs | 1.454 µs | 1.230× | 25/25 |

The candidate and controlled overlay preserve the lazy annotation callback and wrapper metadata. First creation leaves functools unloaded. The same-binary overlay uses the previous build's native extension and only replaces the tested Python module.

The 14-configuration runtime grid checks Richards, small ratio, keyword dispatch, floating point, bit mixing and mixed negative-divisor arithmetic against CPython. Jython 2.7.5 and GraalPy run the portable workloads. Direct creation timings apply to the Psyco proxy API. Historical canonical pyperformance coverage is 95/97.

- [Runtimes, outcomes, ranks, geomeans and resource measurements](2026-12-27-frame-proxy.json)
- [Raw candidate measurements](2026-12-27-frame-proxy-candidate-raw.json.gz)
- [Raw integrated measurements](2026-12-27-frame-proxy-integrated-raw.json.gz)
- [Prior manifest coverage](2026-12-27-pr34-manifest-followup.md)

Reproduce the focused measurements from the same CPython version with the engine paths from the JSON. Run the driver with `PYTHONPATH=benchmarks/competition python benchmarks/competition/frame_proxy/measure.py CONFIG.json OUTPUT.jsonl --cpu CPU`.
