# Psyco3 frame startup and Richards control

The bounded global-prefix rejection passed runtime correctness and did not improve Richards first-result CPU time in the 21-pair primary control. The patch remains an experiment.

The separate mode frontend defers importing _frame_mode and _loops until the first mode use. Fresh-process paired tests distinguish plain import, first profile registration, first bound result, and steady-state timing. The Richards drivers check the original pyperformance scheduler result on every trial.

Raw JSONL retains measured process and workload timings. The import controls include an A/A baseline. The paired.py driver regenerates ranks and paired comparisons. Whole-suite per-case fixed-loop samples and coverage are in the CSV and metadata. Specialized Cython, Numba and Nuitka results are distinct from interpreter results. Unsupported benchmarks and unobserved alternatives do not contribute to geomeans. Jython's compatible workloads use the Python 2.7 runtime.

The full-suite CPU 2 groups overlapped with a probe build, so they were rerun on CPU 2 after the build and tests finished. The raw archive preserves both sets. The CSV substitutes complete matching repeats. The separate regression rechecks keep their own sample counts and ratios.

The follow-up pickle experiment reduced branch work in the short-frame SIMD guard. It had no reliable gain for the intended record and was kept as an experimental diff. The one-field figure cannot measure the optimization because that shape does not take the graph fast path. MessagePack data has a separate table.

The tested source tree, integration reference, controls, and release decision are recorded in metadata.json.
