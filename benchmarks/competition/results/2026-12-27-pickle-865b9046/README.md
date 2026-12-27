# Optional fields in bounded pickle plans

PR 54 tests a fixed NONE opcode, with one owned reference returned per decoded slot. Aliasing, key construction, hooks and general stream semantics remain subject to the existing guards and standard-library fallback. This is a trusted-data speed experiment, not a guarantee of Python compatibility.

The base is af6ce6e2075d1602fbc5a63e389265c8d915781b. The previous build is 2382cba8. The final candidate is 942d13af84d91950e9bfb8bf7dd2c9b64a386986 and the clean integrated build is 865b9046ed3d222b9fc4a2b37f15d952c9df009b. Both use source tree 1a3b45498883f0b98aad098b9227c86abeaa4f2f. The pre and ready trials were discarded after larger losses on distinct rows. Only final and post represent the reviewed implementation. No timing from a discarded build is pooled with those results.

## Protocol 5, paired CPU times

Values greater than one favor the tested build. Each value is the median of comparator time divided by tested time within a pair. The msgspec comparison uses MessagePack and is contextual only. It is excluded from pickle ranks. A record has three ordinary fields. The optional case has two None fields and one small integer. Null16 contains 16 None values. Rows means 24 separate records with shared key objects. Mixed adds a nested list and exercises fallback.

| Phase | Case | Operation | Comparison | Faster pairs | Ratio |
|---|---|---|---|---:|---:|
| final | optional | loads | base | 520/606 | 3.551 |
| final | optional | loads | _pickle | 518/606 | 3.140 |
| final | optional | loads | msgspec | 227/606 | 0.947 |
| final | optional | dumps | base | 575/606 | 7.732 |
| final | optional | dumps | _pickle | 571/606 | 6.744 |
| final | optional | dumps | msgspec | 469/606 | 1.262 |
| final | null16 | loads | base | 531/606 | 2.768 |
| final | null16 | loads | _pickle | 512/606 | 2.556 |
| final | null16 | dumps | base | 561/606 | 6.616 |
| final | null16 | dumps | _pickle | 567/606 | 6.032 |
| final | record | loads | base | 320/606 | 1.010 |
| final | record | loads | _pickle | 508/606 | 3.019 |
| final | record | loads | msgspec | 192/606 | 0.926 |
| final | record | dumps | base | 324/606 | 1.005 |
| final | record | dumps | _pickle | 562/606 | 6.111 |
| final | record | dumps | msgspec | 459/606 | 1.253 |
| final | bool16 | loads | base | 267/606 | 0.976 |
| final | bool16 | loads | _pickle | 509/606 | 2.536 |
| final | bool16 | dumps | base | 244/606 | 0.986 |
| final | bool16 | dumps | _pickle | 565/606 | 5.919 |
| final | ascii16 | loads | base | 313/606 | 1.003 |
| final | ascii16 | loads | _pickle | 499/606 | 2.423 |
| final | ascii16 | dumps | base | 352/606 | 1.007 |
| final | ascii16 | dumps | _pickle | 575/606 | 5.133 |
| final | rows | loads | base | 335/606 | 1.013 |
| final | rows | loads | _pickle | 472/606 | 1.878 |
| final | rows | dumps | base | 207/606 | 0.979 |
| final | rows | dumps | _pickle | 554/606 | 5.633 |
| final | mixed | loads | base | 297/606 | 0.997 |
| final | mixed | loads | _pickle | 231/606 | 0.921 |
| final | mixed | dumps | base | 299/606 | 0.997 |
| final | mixed | dumps | _pickle | 212/606 | 0.871 |
| post | optional | loads | base | 497/606 | 3.322 |
| post | optional | loads | _pickle | 494/606 | 3.713 |
| post | optional | loads | msgspec | 263/606 | 0.972 |
| post | optional | dumps | base | 553/606 | 11.464 |
| post | optional | dumps | _pickle | 540/606 | 8.472 |
| post | optional | dumps | msgspec | 430/606 | 1.257 |
| post | null16 | loads | base | 481/606 | 2.703 |
| post | null16 | loads | _pickle | 488/606 | 2.516 |
| post | null16 | dumps | base | 562/606 | 7.840 |
| post | null16 | dumps | _pickle | 556/606 | 8.915 |
| post | record | loads | base | 324/606 | 1.011 |
| post | record | loads | _pickle | 505/606 | 3.436 |
| post | record | loads | msgspec | 262/606 | 0.958 |
| post | record | dumps | base | 334/606 | 1.011 |
| post | record | dumps | _pickle | 544/606 | 11.916 |
| post | record | dumps | msgspec | 466/606 | 1.259 |
| post | bool16 | loads | base | 259/606 | 0.972 |
| post | bool16 | loads | _pickle | 479/606 | 2.531 |
| post | bool16 | dumps | base | 269/606 | 0.993 |
| post | bool16 | dumps | _pickle | 553/606 | 6.544 |
| post | ascii16 | loads | base | 282/606 | 0.990 |
| post | ascii16 | loads | _pickle | 489/606 | 2.411 |
| post | ascii16 | dumps | base | 317/606 | 1.002 |
| post | ascii16 | dumps | _pickle | 549/606 | 5.204 |
| post | rows | loads | base | 294/606 | 0.994 |
| post | rows | loads | _pickle | 438/606 | 1.922 |
| post | rows | dumps | base | 246/606 | 0.985 |
| post | rows | dumps | _pickle | 548/606 | 6.185 |
| post | mixed | loads | base | 286/606 | 0.992 |
| post | mixed | loads | _pickle | 240/606 | 0.917 |
| post | mixed | dumps | base | 309/606 | 1.007 |
| post | mixed | dumps | _pickle | 239/606 | 0.879 |

## Reproduction and limits

Use CPython 3.12 with replay.py to regenerate timings, paired statistics and geometric means byte for byte. The raw gzip archives contain the individual observations indexed by relative path. Drivers include trial patches. Replace /opt/experiment and /opt/runtimes with matching installations before rerunning the programs. Build the core using GCC with PSYCO_PGO=1. The default here is PYTHON_JIT=0 unless recorded otherwise. Meta includes platform, versions, code and installed sizes and last-write times. Short screens on shared hardware have high variance. Paired sign tests are unadjusted, and repeated samples within one process need not be independent.

The microbenchmark uses 128 warmup calls, four discarded batches, 101 sampled batches per seed and randomized order followed by its reverse. Each result is checked against reference data. The first three seeds per main run use CPU 5. The additional pre-trial seeds use CPU 3. All comparisons within each pair use a common CPU. The wider pickle screen uses 24 warmup batches and 21 rounds. Jython only covers compatible protocol 2 cases. The published build lacks this native API and uses its ordinary pickle path. Other formats and compiler adapters are separate groups. Compiler adapters can delegate pickle to the runtime. No compiler construction cost or universal ranking is inferred. The pressure case named miss became eligible with this change. Nested records remain a fallback control.

See coverage.csv for per-engine pyperformance coverage and age. Unrun partitions have no score. Cinex was not identified as a runnable distinct implementation. Other unavailable cases are not counted as wins. The cross-version tests rebuild the codec against matching core installations on 3.10 through 3.15 including 3.14t and 3.15t. The two clean 3.15.3 builds each ran 27 codec tests, 74 portable tests, 245760 arithmetic comparisons, 1310 upstream tests including 60 skips, 28350 nullable round trips, 5940 changes and 12474 longer row checks. This coverage includes fallback.

## Coverage in this run

The first post-only partition covers 26 workloads across additional domains. A second partition covers the remaining 41 workloads. Each uses two rounds on the installed code. Parent comparisons are available for the interleaved subset. Only successful fixed-loop task-zero observations are counted. Missing competitor data is never imputed. See previous results at 2026-12-27-pickle-af6ce6e2. Compiler adapters, non-pickle formats and Python 2 cases are kept separate. The graph path requires Linux x86-64 with the GIL. Architecture and free-threaded checks can use the standard library or non-graph paths. The CPython and PyPI controls in the warm series measure the available pickle API. Missing compiler build times and workload-specific allocations are not inferred.

The separate comparison of 13 noisy screens used seven additional rounds per workload on CPU 4. Standard-library startup was repeated on CPU 3. Initial and repeat results are stored separately. The first phase and final candidate have different generated code. The final candidate and post-merge site have identical native text sections.

## Independent measurement method

A second driver on CPU 0 interleaves the installed public psyco.pickle functions with CPython 3.15.3 _pickle. It uses 256 initial checks and five discarded rounds followed by 61 pairs of randomized and reversed batches. For the optional protocol 5 record, wall-clock median paired ratios were 5.11 for dumps and 3.07 for loads on the candidate. After integration, dumps won 60/61 pairs at 5.14 and loads won 56/61 at 2.87. These ratios are smaller than some process CPU estimates above. Use both series to judge variability. The ordinary three-field record still lost against msgspec on loads in the post CPU comparison. Dense bool16 loads and ordinary row writes showed small losses against the parent. Nested fallback is slower than direct _pickle.

This release evidence applies to the specified inputs and reference, not every pickle workload. Jython 2.7.5 and GraalPy have separate cold-start observations including process RSS in cold-runtime.jsonl. The JVM command and Java version are recorded. The Java process uses its default JIT settings unless explicit options appear in that command. Timings are not normalized to different protocols.
