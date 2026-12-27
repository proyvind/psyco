# Common runtime benchmarks

The worker accepts Python 2.7 and modern Python 3 syntax. It checks its output for every batch and records first-call time, warmup batches, five measured batches and process memory. The matrix runner varies the order across fresh processes. Compare result values against the plain CPython reference before comparing times. This is a shared workload subset, not the entire pyperformance suite. Jython implements Python 2.7, so language-specific Python 3 tests require a separate suite.

Install `pyperformance` in the Python used to launch `run.py`. Provide absolute interpreter commands in a JSON configuration, for example:

```json
{
  "CPython": {"command": ["/path/to/python3"]},
  "CPython JIT": {"command": ["/path/to/python3"], "jit": 1},
  "Psyco3 source": {"command": ["/path/to/python3"], "mode": "psyco", "pythonpath": "/path/to/psyco/src"},
  "Jython": {"command": ["java", "-jar", "/path/to/jython-standalone.jar"]},
  "GraalPy": {"command": ["/path/to/graalpy"]},
  "CinderX": {"command": ["/path/to/python3.14"], "mode": "cinderx"},
  "Numba": {"command": ["/path/to/python3"], "mode": "numba"}
}
```

Run with an available CPU ID and an empty results directory (Linux):

```sh
python benchmarks/competition/run.py engines.json --workspace /tmp/psyco-bench --cpu 4 --rounds 3
```

The runner extracts Richards from the installed pyperformance release and adds `print_function` for Python 2 parsing. For Cython and Nuitka, use `--prepare-only` first, then compile both `kernels.py` and the prepared `richards_source.py` as modules into the workspace subdirectories `cython-build` and `nuitka-build`. Use `mode: "cython"` or `mode: "nuitka"` and a compatible interpreter. Numba uses `njit` only on five supported numeric cases, with compilation included in first-call time, and skips unsupported cases. The Cython and Nuitka variants compile the same source without manual type annotations.

Use a different CPU for the launcher itself when possible. The worker processes inherit a fixed CPU affinity via `taskset`. Run builds and other CPU-intensive work outside the measurement window.

Psyco uses explicit proxies for individual kernels and module-scoped profiling for Richards. The JIT startup command measures a cold interpreter process executing `print(42)`; it does not import the optional acceleration package. For longer warmup experiments, set `PSYCO_BENCHMARK_WARM_SECONDS` and `PSYCO_BENCHMARK_WARM_BATCHES`. Set `PSYCO_BENCHMARK_WORKLOADS` to a comma-separated subset of case names. Compare separate trials with the same policy and report the actual versions and flags.

To validate results and generate summary medians, provide the exact labels used in the configuration:

```sh
python benchmarks/competition/summarize.py /tmp/psyco-bench/matrix-results.jsonl results.csv \
  --reference CPython --candidate 'Psyco3 source'
```

### Cold import and first useful result

`cold.py` accepts the same engine configuration as `run.py`, and writes
one record per fresh process (refuses to overwrite existing runs):

```sh
python benchmarks/competition/cold.py engines.json cold.jsonl --cpu 2 --rounds 25
```

The phases are intentionally distinct: `startup` measures the wall time
of a new process running `print(42)`; `stdlib` times importing JSON;
`import` measures accelerator import/initialization only; `first`
measures initialization, specialization (where applicable), and the first
checked integer-loop result. Both wall and internal time are retained.
Jython uses the Java monotonic clock and the same compatible workload.
Cython and Nuitka are not ranked on the first-result probe: it does not
build their separate compiled artifacts. Their recorded bare process
launch is a CPython launch, not compiled application startup.
Results of the warm, full workload matrix remain separate.

Use `--ratio-only` for a fresh process that evaluates true division
with positional arguments 9 and 2 and checks 4.5. The timer includes
accelerator setup and the first call. Startup is recorded separately.
Keep Numba in its own compiler class. Use `thread_queue.py --timeout 95`
when a cold JVM needs more than the default 20 seconds. The timeout
covers one process and does not change the measured sample duration.

See the [bound method](results/2026-12-27-bound-creation.md) and
[binary expression](results/2026-12-27-cold-binary.md) measurements
for paired controls, individual results, environment and raw samples.

Use `cold_summary.py` to generate per-engine/phase medians, spread and ranks:
```sh
python benchmarks/competition/cold_summary.py cold.jsonl cold.csv
```

### Float-local specialization and pyperformance manifest grid

`float-locals` uses the same numeric operations as `float-literals` but
stores intermediate values in locals. To additionally defeat the
constant-argument repeated-call case, select the varying-input checksum
workload. The first-result field for this workload is one initial call;
the warmed samples are per element of a 4,096-element, checked sequence.

```sh
PSYCO_BENCHMARK_VARYING=1 \
PSYCO_BENCHMARK_WORKLOADS=float-locals,float-locals-varying,float-literals,average-1000,richards \
PSYCO_BENCHMARK_WARM_SECONDS=0.45 PSYCO_BENCHMARK_WARM_BATCHES=100 \
python benchmarks/competition/run.py engines.json --workspace /tmp/focused --cpu 4 --rounds 7
```

The broader pyperformance manifest grid resolves benchmark names, aliases
and options through the installed pyperformance manifest. It executes only
unmodified compatible Python workers, without fetching dependencies. The
fixed-loop pilot measures one worker-task index, not all tasks a script may
register; use `--task` to select another. A successful worker is not an
independent cross-engine numerical oracle. Report failed assertions, missing
dependencies, unsupported Python versions and timeouts rather than counting
them as losses or victories. The common Python 2.7/3 matrix covers Jython and
the separately compiled Cython/Nuitka/Numba workloads; the Python 3
pyperformance grid does not.

```sh
python benchmarks/competition/suite.py engines-python3.json suite.jsonl \
    --dependencies /path/to/pure-deps --cpu 6 --rounds 2 \
    --workloads pickle pickle_dict unpickle regex_compile sqlite_synth
python benchmarks/competition/grid_summary.py suite.jsonl --suite \
    --csv suite.csv --summary suite.json
```

`grid_summary.py` accepts gzip-compressed JSONL partitions as well as plain
JSONL. It records per-case medians, spread, first-result latencies, relative
speed and ranks separately for general interpreters and specialized
compilers. Its JSON summary reports matched-workload geomeans and process
RSS, startup and CPU time fields where observed; these process-level metrics
do not imply per-workload allocation measurements.

The varying-input matrix also includes `float-copy-varying`, which checks
chained assignment to two locals before the arithmetic. On an offline
runner, pass `--richards-source /path/to/run_benchmark.py` with the pinned
upstream pyperformance worker, and record its version and checksum alongside
the results. The runner applies the same Python 2 print compatibility line.

The varying-input case `float-overwrite-varying` measures a numeric value
discarded by a repeated assignment target. The interpreter decides whether
the bytecode uses a stack swap or an explicit discard.

The varying-input workload `keyword-dispatch-varying` passes twelve explicit
keywords. Its integer checksum is verified against a positional-call oracle.
The first observed call includes both argument binding and any lazy setup.

Set `PSYCO_BENCHMARK_NEGATIVE_DIVISOR=1` to add `negative-divisor-loop`
and `negative-divisor-mixed-varying`. Both use the same signed integer
floor-division and remainder semantics with Python 2.7 and Python 3. The
second case converts the integer result to a float using true division.
Each loop sample starts with a different seed, and each mixed-call batch
uses 4,096 varying signed inputs with a checked checksum.

Run `python tools/check_signed_divisor_paths.py` with an installed candidate
to check all 64 negative divisors. The probe compares result types and float
bits against CPython and verifies which backend handles each expression.

### Guarded field calls

Run `taskset -c 7 python benchmarks/competition/field_call.py plain` for
an unaccelerated control or use `psyco` to measure explicitly proxied
predicates with an installed Psyco3 build. Select a CPU available on the
runner and interleave fresh processes across configurations. The probe
checks a single field read and a short-circuit predicate over the same 96
receivers. Post-warmup samples include the common caller loop, and initial
samples include proxy setup where applicable. Use the Richards workload
in the common grid to measure automatic selection in a larger program.

### Ordered pool comparisons

The two workers registered by pyperformance 1.14.0 for `concurrent_imap`
measure different APIs. Keep separate outputs and summaries. Task 1 uses
a thread pool with the default context. For task 0, `--mp-start spawn`
selects a fresh Python interpreter per child. Label it explicitly and
keep it separate from the platform default. Omitting the option leaves
multiprocessing untouched. Run the untimed oracle in each matching
interpreter environment with the same mode and dependency paths.

```sh
python benchmarks/competition/imap_oracle.py plain
python benchmarks/competition/suite.py engines-python3.json threads.jsonl \
  --dependencies /path/to/pure-deps --cpu 6 --workloads concurrent_imap --task 1
python benchmarks/competition/suite.py engines-python3.json processes.jsonl \
  --dependencies /path/to/pure-deps --cpu 6 --workloads concurrent_imap --task 0 --mp-start spawn
```

The oracle checks all 1,000 integers in order with two workers and a chunk
size of ten. Child processes in the spawn comparison run the upstream
worker without inheriting a parent's JIT state. Results include pool startup.

### Three-argument plans and wide integer fallback

See [the compound first-result grid](results/2026-12-27-compound.md)
and [the wide-argument grid](results/2026-12-27-wide.md). Engine names
identify stages within each report. Resolve the SHA mapping for that report
before comparing measurements. The cold and warm series use different clocks
and initialization boundaries.

Run these probes from this directory with a fresh output directory and
the exact installed revision on the Python path. The configuration for the
compound probe maps the two labels "Integrated devel PGO" and "Tested PGO"
to absolute site directories. For the wide probe also provide "CPython 3.15"
with a null site path, "Psyco3 PyPI 3.15" and "Previous integrated PGO".
Use an absolute path to the selected CPython interpreter as PYTHON.

```sh
PYTHONPATH="$SITE" "$PYTHON" -S frame_proxy/compound_oracle.py
PYTHONPATH="$SITE" "$PYTHON" -S frame_proxy/word_oracle.py
PYTHONPATH="$PWD" "$PYTHON" frame_proxy/compound_first.py "$OUT"
PYTHONPATH="$PWD" "$PYTHON" frame_proxy/wide_arguments.py "$SITES" "$OUT/wide.jsonl" 2 25
"$PYTHON" cold.py "$ENGINES" "$OUT/cold-compound.jsonl" --cpu 6 --rounds 7 --compound-only
```

For matched common-worker runs, `run.py --alternate` requires exactly two
engines. Their order reverses every round. Use an even round count to balance
first position. Set `PSYCO_BENCHMARK_PROCESS_TIME=1` only on Python versions
that implement time.process_time. This measures CPU consumed by the worker
in place of elapsed time for the timed batches. Startup and process wall
time are still elapsed time. Keep those panels in separate files.

## Binary bitwise startup

Use CPython 3.15 with a GIL build for the frame compiler. Set PYTHONPATH to
this directory for the harness. Keep the engine sites separate. In an empty
stage directory, create cold-engines.json mapping "Integrated devel PGO"
and "Tested PGO" to their installed site paths. Run

```sh
python frame_proxy/bitwise_first.py STAGE
PYTHONPATH=SITE python -S frame_proxy/bitwise_oracle.py
python cold.py STAGE/broad-engines.json STAGE/xor.jsonl --cpu 3 --rounds 5 --timeout 95 --xor-only
```

The first command uses CPU 2, 24 alternating pairs per expression and
a new process with site disabled for each measurement. The second checks
five warmed operations and their tracing behavior. The third compares the
time from just before import to the first checked XOR. It excludes process
launch. For the SciMark, XML and logging task panels, run suite.py with
--rounds 3 --loops 1 and one --task index per output. Use 0 through 4 for
scimark, 0 through 3 for xml_etree and 0 through 2 for logging. Compare
the actual registered benchmark names before aggregating any times.

Recompute cold medians, paired ratios and dispersion from either the raw
JSONL or a compressed archive with the command below. The check rejects
missing pairs, duplicates, wrong answers and inconsistent phase totals.

```sh
python frame_proxy/bitwise_summary.py results/2026-12-27-bitwise-post-other.json.gz
```

To check unrelated startup paths, run the first-result driver with
`--controls` on CPU 0. Pass the resulting arithmetic-control.jsonl to
bitwise_summary.py with `--controls`. This uses 60 pairs per operation.
