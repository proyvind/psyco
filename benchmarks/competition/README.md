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
