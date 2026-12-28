# Psyco3 short flat-list pickle experiments

Workloads and timing are from one Linux x86-64 external runner. Separate processes were interleaved on a fixed CPU.
CPython exact wire bytes were checked on every pickle fixture. The regression suite separately checks cycle and alias identity.
The first single-record dictionary experiment tried batched dictionary construction. It passed correctness and failed to improve read time.
Universal lazy memo initialization improved small flat lists but its long-list timing was not robust.
A separate short-frame encoder repeated work when a nested item was found. That candidate was left out of devel.
The single-pass lazy memo variant retained a measurable long-list slowdown and was left out of devel.
The guarded short-frame candidate validates exact integers from the tail before writing any bytes. Longer lists enter the established writer. The final head also checks both list boundaries before entering the short encoder. The tight control reverses module load order and interleaves seven ABBA groups within each batch.

Integrated commit `0c16ea5ff76c7e7db6497d5c9940f211b2ef9e38` from PR #64.

The clean integrated build was retested separately in 29 matched priority batches per workload and protocol.

| Post-merge workload | Protocol | CPU speedup | Faster batches |
| --- | ---: | ---: | ---: |
| flat-16 | 4 | 1.2773× | 29/29 |
| flat-16 | 5 | 1.2689× | 29/29 |
| flat-8 | 4 | 1.4090× | 29/29 |
| flat-8 | 5 | 1.3987× | 29/29 |
| flat-999 | 4 | 1.0022× | 15/29 |
| flat-999 | 5 | 0.9972× | 14/29 |
| late-nested-16 | 4 | 0.9959× | 10/29 |
| late-nested-16 | 5 | 0.9945× | 9/29 |

| Workload | Protocol | Revised guard CPU speedup vs baseline | Faster trials |
| --- | ---: | ---: | ---: |
| flat-8 | 4 | 1.2853× | 29/29 |
| flat-8 | 5 | 1.2705× | 29/29 |
| flat-16 | 4 | 1.1996× | 29/29 |
| flat-16 | 5 | 1.2009× | 29/29 |
| flat-32 | 4 | 1.0264× | 29/29 |
| flat-32 | 5 | 1.0237× | 25/29 |
| flat-999 | 4 | 0.9910× | 8/29 |
| flat-999 | 5 | 0.9971× | 12/29 |
| late-nested-16 | 4 | 1.0137× | 23/29 |
| late-nested-16 | 5 | 1.0145× | 26/29 |
| late-wide-16 | 4 | 0.9668× | 12/29 |
| late-wide-16 | 5 | 1.0137× | 16/29 |

The bounded probe follow-up is PR #65, integrated as `bff95f28f7acd4160b000a17aec0bef180dc22d0`.
Its separate 29-block controls cover 32-element and 999-element flat lists and mixed integer widths. The larger-suite tail build is the previous integrated tree for this follow-up.

| Clean follow-up workload | Protocol | CPU speedup | Faster batches |
| --- | ---: | ---: | ---: |
| flat-32 | 4 | 1.0443× | 23/29 |
| flat-32 | 5 | 1.0396× | 23/29 |
| flat-999 | 4 | 0.9981× | 14/29 |
| flat-999 | 5 | 0.9972× | 14/29 |
| mixed-32 | 4 | 1.0521× | 24/29 |
| mixed-32 | 5 | 1.0462× | 26/29 |

The follow-up pyperformance screen compares the selected candidate tree, identical to integrated devel, against the prior built tree. The separate focused suite includes the published wheel and the two CPython configurations.

The follow-up codec matrix repeats the protocol 2 and 5 workload grid. The separate protocol 2 supplement includes Jython. The same-process control checks apparent crossings on the unaffected fallback and read paths with 29 matched CPU-time batches.
The warmed tables use separate rank groups for the MessagePack format.
The paired CPU recheck did not reproduce the apparent pure Python pickle regression from the short wall-clock screen. CPython remained faster on that workload.
Specialized compiler measurements are distinct from interpreter measurements.
Jython has comparable Python 2.7 workloads and pickle protocol 2. Protocols 4 and 5 require a supporting runtime.
The raw JSONL files retain the observed startup, warm-up, RSS, CPU and per-run timing fields when the driver provides them.
The earlier verified competition history covers configurations and areas omitted from this round. No runnable Cinex or dill was found in the included runner. Existing Cython and Nuitka binaries were reused, and their build times were not remeasured.
Pyperformance CSVs provide medians, median absolute deviations and observed coverage for the named build.
The list experiment archive includes the benchmark and aggregation drivers. Run list_abba_summary.py with its JSONL file and the two engine names to regenerate the paired table.
The CPython pickle fallback stays available for out-of-scope values, cycles and aliases. To regenerate the post-merge table, run tight_summary.py on post-merge-tight.jsonl.
