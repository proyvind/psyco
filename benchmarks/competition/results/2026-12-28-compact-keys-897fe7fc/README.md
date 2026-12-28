# Psyco3 compact ASCII pickle keys

Prior devel `f347dc48462d25e048c24750e964ca9657f93c08`, PR head `540f829747c23fee65091bc9e2abbd822c8b686f`, integrated devel `897fe7fc9235fe54afbcf57dc5679e2a0e150fc4`. The reviewed PR head and the integrated commit have the same source tree.

## Warm decode after clean installation

| Workload | Prior median (ns) | Integrated median (ns) | Paired speedup | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| `single_char/loads/p4` | 98.56 | 89.72 | 1.083× | 21/25 |
| `single_char/loads/p5` | 105.34 | 97.88 | 1.057× | 18/25 |
| `single_float/loads/p5` | 163.62 | 151.46 | 1.044× | 16/25 |
| `single_bool/loads/p4` | 127.92 | 124.88 | 1.048× | 17/25 |
| `single_bool/loads/p5` | 138.13 | 132.70 | 1.033× | 19/25 |
| `single_short/loads/p5` | 130.47 | 131.00 | 1.007× | 14/25 |

The single-character cases improved in the candidate and in the clean integrated build. The small-record observations against MessagePack did not establish a new competitive crossover. The controls cover process startup, Richards and the standard-library dictionary fallback.

## Reading and replaying the matrix

The CSV reports individual medians, median absolute deviation, p95, rank and paired ratios. A ratio above one favors the reference in that batch. For Python workloads, the first declared pyperformance task is selected and the exact loop count is retained per row. One-pass pyperformance samples are exploratory. Use the repeated, interleaved runs for the priority comparisons. Coverage and timestamps are in coverage.json. Raw measurements and pinned configuration are in the raw archives.

Rebuild the listed Psyco3 commits using CPython 3.15.3, GCC and PSYCO_PGO=1. Substitute paths to the equivalent installed runtimes and packages for the path markers in the archived JSON configs. The included codec_pair.py takes prior, candidate, published and dependency package directories followed by the round count. It passes identical pickle bytes to the pickle engines and checks the outputs. Cold decode takes named site directories. The pyperformance driver takes an engine config and an output JSONL path. See metadata.json for affinities, runtime versions and feature limitations. The Jython and GraalPy commands and flags are recorded in the raw engine configurations. MessagePack results refer to a different wire format.
