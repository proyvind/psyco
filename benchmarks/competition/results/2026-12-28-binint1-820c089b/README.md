# A0 pickle integer opcode scan

Base `897fe7fc9235fe54afbcf57dc5679e2a0e150fc4`, candidate `a83a22ff71a014911523c392368dc0fa3b973de8`, verified devel `820c089b198237948147d7c50488640c6c5d1c97`.

The incremental reader checks eight BININT1 tags per complete block. The guarded version skips the block reader when the first tag is wider. A mismatched block is handled by the existing scalar parser. The raw dialed-in probes include the previous build, an A/A control, the candidate or integrated build, the published build, CPython _pickle and MessagePack. The CSV covers the wider runtime and pyperformance runs. See metadata.json for the source of each batch and the pinned versions. Some exploratory results use the first prototype. Integrated timings use the merged source when present.

For a replay, substitute the installed runtimes and packages for path markers in each JSON configuration. Use compare_lists.py with one or more name=site arguments and the listed round count and affinity. The inputs and outputs are checked across engines before measurement.

## Warm decode on the clean integrated build

| Input | Prior median (ns) | Integrated median (ns) | Paired speedup | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| `flat_32/loads/p4` | 155.81 | 146.25 | 1.103× | 21/25 |
| `flat_32/loads/p5` | 161.58 | 140.37 | 1.054× | 15/25 |
| `flat_512/loads/p4` | 2509.62 | 2291.53 | 1.160× | 17/25 |
| `flat_512/loads/p5` | 2576.07 | 2270.00 | 1.184× | 19/25 |
| `wide_mix/loads/p5` | 647.07 | 585.10 | 1.029× | 15/25 |
| `pyperformance_unpickle_list/loads/p5` | 2021.13 | 1746.22 | 1.112× | 13/25 |

The previous build already led the compatible CPython codec for these flat lists. The ranking does not imply a new competitive crossover. The cold probes separately record process startup, module import and first checked decode.
