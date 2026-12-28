# Psyco3 short write bursts

Integrated tree `52bfc7bf7b9c017a443c7c331c3fa9c649ab5274` was rebuilt and installed with GCC PGO on Linux x86-64.
The previous devel build is `8f6fa5d8`. The published reference is PyPI `1.7.0a8`.
The change applies to read-trained plans with at most eight scalar slots. The first eight successful writes run in C, and the ninth installs the ordinary generated writer.
Large graphs and dump-trained plans use their existing paths. Fresh keys, alias identity and exact wire bytes are checked outside measured intervals.

## Measurements

Each row uses 31 randomized paired trials on one pinned CPU. The uninterrupted workflow executes 17 loads and eight dumps on the same input, with no timing or executable-map reads between operations.
The burst tables also show the individual ninth write and sums of timed calls. The ninth call includes compilation. Its cost must not be read as steady throughput.
A/A controls and longer paired warm trials are in the raw archive. The always-scalar trial was rejected after warm throughput losses. It has separate raw files.

| Protocol | Input | Workflow CPU vs parent | vs PyPI 1.7.0a8 | vs stock CPython | vs CPython JIT |
| --- | --- | ---: | ---: | ---: | ---: |
| 4 | single record | 1.413× | 1.438× | 0.967× | 0.928× |
| 4 | shared records | 1.253× | 1.249× | 0.959× | 0.924× |
| 5 | single record | 1.357× | 1.301× | 0.907× | 0.921× |
| 5 | shared records | 1.308× | 1.304× | 0.951× | 0.968× |

## Correctness and scope

The clean integrated install passed 32 codec tests, 76 port checks, 245,760 arithmetic comparisons, 20,000 pickle differential comparisons and 1,372 predicate comparisons. The upstream pickle suite collected 1,310 tests with 60 skips.
Candidate UBSan with executable permission denied exercised 16 scalar writes, 112 CPython fallbacks and 128 reader hits.
The PR checks passed source packaging and both Linux x86-64 and AArch64 wheel jobs. The timing and native graph measurements are Linux x86-64.
The exact integrated pyperformance screen has 663 observations, 97 of 97 cases with a successful observation, and 0 failed observations.
The general matrix contains the compatible cases for CPython, PyPy, CinderX, GraalPy and Jython. Specialized compiler results have separate rankings. Jython can run the Python 2-compatible workloads and pickle protocol 2. No runnable Cinex or dill was available.
Cold startup, first result and steady state are listed separately. Jython completed three same-core queue retries with a longer per-engine timeout. Its cold JVM results use the same CPU as their corresponding comparison rows. The initial short-timeout errors are recorded. Nine original JVM probe outputs were recovered by checking the known JVM warning and the expected numeric result.
MessagePack is a separate wire format. Its results are not counted as pickle compatibility or in pickle-format rankings.
The initial general wall-time screen gave 0.864× over 12 comparable kernels. A pinned seven-pair CPU-time repeat gave 1.015× over the same kernels. Float loop gave 1.013×, float literals 0.996× and Richards 1.052× in the repeat. The integrated and previous native JIT .text sections are byte-identical.
The three-pair priority screen gave Richards Super a 0.756× wall-time median for the adaptive candidate. The 31-pair targeted run gave 1.012× on thread CPU time and 0.965× on wall time, with counts checked on every run.
A short warm-up control compared two copies of the same build. The observed differences in that control informed whether warmed shifts were repeatable. The longer 62-pair record control gave 1.013× for protocol 4 dumps after promotion.
The earlier pyperformance trial used the superseded one-write candidate. Its raw records are historical only. A tool invocation rewrote installed ELF files during that trial. The affected observations are excluded from integration decisions.
The separate record-load experiment had a median paired CPU ratio of 1.002× and won 31 of 62 trials. The A/A median was 0.975×. It was kept out of devel.
Warm allocation probes show traced live blocks and peak traced bytes. Executable mappings and process peak RSS are reported separately. Cython and Nuitka use verified existing binaries in the general screen. Their build times were not remeasured in this pass.
Timing details, error rows, configuration and raw samples are available in the CSV tables and the replay archive. Reported ratios use matched trials and apply only to the identified workload.
Unpack raw-and-drivers.zip and run python drivers/replay_reports.py to check the workflow, burst and warmed tables against their integrated samples. The pyperformance ledgers and launch configurations are also included. Superseded experiments and A/A controls are in experiments.zip.

### Matched pyperformance summary

| Reference | Workloads with paired results | Geometric mean speedup |
| --- | ---: | ---: |
| Integrated devel PGO | 97 of 97 | 1.0627× |
| CPython 3.15 | 97 of 97 | 0.9724× |

### Free-threaded test correction

PR #63 guards an optional counter assertion in the codec test. The final integrated commit is `0bbd75f0819bf9228ca9179fcbf731e4d007e87d`. It passed 32 codec tests with and without the GIL and 16 subinterpreter runs.
The clean final install was checked in 15 paired trials per shape. Workflow CPU speedup versus the pre-optimization build ranged from 1.279× to 1.482×. Neither stock nor JIT CPython had a repeatable new loss across the two integrated runs.

