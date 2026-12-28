# Opt-in JSON encoder experiment

Run from this directory on Linux x86-64 with AVX2, GCC, CPython 3.14
with GIL and development headers, Psyco3 exposing cpu_features, orjson
and msgspec. No package installation or global hooks are added by this code.

    python3 build.py
    python3 regression.py
    for i in 0 1 2; do python3 bench.py final$i.jsonl; done
    python3 summarize.py

The experiment assumes unmodified CPython json defaults. Only default
positional calls use the accelerator. Exact lists and dicts use an 8192-byte
scratch buffer with at most four container levels. Unsupported cases fall
back to json.dumps and may pay for a partial traversal. ASCII strings of
at least 256 characters use SIMD detection and switch to two-pass escaping
after 64 escapes. Unicode uses CPython's own string encoder.

The runner reuses fixture assignments from both adjacent pickle benchmarks.
Reported times are microseconds per call, median of three process medians
of 21 shuffled batches. Compare stdlib and proto for identical str output.
utf8 includes compact formatting and encoding to bytes. orjson and msgspec
produce bytes directly. All decoders consume identical compact UTF-8.
There is no prototype decoder. Run without -O.
