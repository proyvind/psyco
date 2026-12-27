# Decoding records in Psyco3 pickle

PR 58 changed how validated fields are read from protocol 4 and 5 frames. It removed the temporary array and its separate reader. The new path copies fresh string keys. Unsupported graphs continue through the standard library. This is a performance screen and a partial compatibility check.

The candidate was 0b9694641843d3f491d65e903eb821e9a803be62. The clean rebuild used 03efa05ed1e15d9ee5d55a1db261924124012f1b. Both have tree 989f53469362c0c927fc58a5be337b60b4592321. The base was f170744c9cec9a768e0c43ea3923003a01270ce7, also the source of the independently installed PyPI 1.7.0a8 wheel. The previous build was 21b5d2d382ccbf86a79a1d26d39bb5538e1bd6cb. All three PGO builds ran on CPython 3.15.3 with the CPython JIT off.

## Matched CPU time per operation

Ratios are median comparator time divided by tested time within each pair. Larger ratios favor the tested build. The two absolute columns are separate medians. MessagePack from msgspec uses a different wire format. It is excluded from pickle rankings.

| Phase | Workload | Op | Base ns | Tested ns | Base ratio | Faster pairs | _pickle ratio | msgspec ratio |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ready | record | loads | 146.56 | 140.79 | 1.0372 | 464/606 | 2.834 | 0.952 |
| ready | record | dumps | 88.04 | 85.72 | 1.0173 | 459/606 | 4.8278 | 1.2854 |
| ready | optional | loads | 137.98 | 133.28 | 1.0399 | 451/606 | 2.9728 | 0.9873 |
| ready | optional | dumps | 86.27 | 84.74 | 1.0177 | 461/606 | 4.9162 | 1.3232 |
| ready | word | loads | 175.86 | 168.45 | 1.0418 | 448/606 | 2.7372 | 0.9598 |
| ready | word | dumps | 92.41 | 90.08 | 1.0196 | 467/606 | 5.1293 | 1.5259 |
| ready | ascii16 | loads | 526.64 | 507.75 | 1.0377 | 453/606 | 2.3336 | 1.0462 |
| ready | ascii16 | dumps | 152.82 | 151.11 | 1.0116 | 424/606 | 5.4949 | 2.1552 |
| ready | bool16 | loads | 437.78 | 394.2 | 1.0633 | 467/606 | 2.5659 | 1.277 |
| ready | bool16 | dumps | 146.18 | 145.07 | 1.0089 | 382/606 | 5.2941 | 2.41 |
| ready | null16 | loads | 395.0 | 378.14 | 1.0192 | 424/606 | 2.5213 | 1.2513 |
| ready | null16 | dumps | 144.86 | 143.13 | 1.0128 | 410/606 | 5.4692 | 2.3389 |
| ready | rows | loads | 1416.71 | 1397.06 | 1.0094 | 369/606 | 1.8169 | 1.4689 |
| ready | rows | dumps | 509.29 | 508.61 | 1.0024 | 330/606 | 5.4117 | 2.7898 |
| ready | mixed | loads | 602.99 | 599.47 | 0.9922 | 262/606 | 0.9161 | 0.3783 |
| ready | mixed | dumps | 629.32 | 644.5 | 0.996 | 249/606 | 0.8847 | 0.2721 |
| ready | range999 | loads | 3989.07 | 3989.73 | 1.0013 | 319/606 | 1.7434 | 1.8675 |
| ready | range999 | dumps | 1255.12 | 1256.5 | 0.9994 | 296/606 | 8.5501 | 3.5418 |
| ready | signed | loads | 3345.07 | 3347.93 | 0.9995 | 295/606 | 1.4987 | 1.3655 |
| ready | signed | dumps | 1146.56 | 1146.9 | 1.0031 | 359/606 | 4.2378 | 1.9967 |
| ready | wide | loads | 1926.29 | 1952.71 | 0.9974 | 281/606 | 1.4229 | 1.2443 |
| ready | wide | dumps | 682.58 | 685.61 | 0.9949 | 280/606 | 2.6269 | 1.4092 |
| ready | fallback | loads | 1395.57 | 1398.18 | 0.9991 | 294/606 | 0.9265 | 0.8041 |
| ready | fallback | dumps | 1718.39 | 1730.05 | 1.0003 | 310/606 | 0.9678 | 0.3378 |
| ready | bytes999 | loads | 3698.25 | 3712.65 | 0.9982 | 279/606 | 1.7709 | 1.8803 |
| ready | bytes999 | dumps | 1100.67 | 1096.53 | 1.0032 | 337/606 | 9.7836 | 3.2713 |
| clean | record | loads | 147.27 | 141.48 | 1.041 | 454/606 | 2.8717 | 0.9569 |
| clean | record | dumps | 86.43 | 85.23 | 1.0137 | 432/606 | 4.9552 | 1.2889 |
| clean | optional | loads | 137.99 | 133.42 | 1.0355 | 419/606 | 2.96 | 0.9896 |
| clean | optional | dumps | 87.49 | 85.02 | 1.0201 | 440/606 | 5.019 | 1.3176 |
| clean | word | loads | 175.53 | 168.41 | 1.0378 | 429/606 | 2.7686 | 0.9578 |
| clean | word | dumps | 91.31 | 89.51 | 1.0187 | 458/606 | 5.2567 | 1.5304 |
| clean | ascii16 | loads | 522.1 | 508.52 | 1.0428 | 441/606 | 2.3454 | 1.0433 |
| clean | ascii16 | dumps | 153.79 | 152.53 | 1.0092 | 392/606 | 5.5131 | 2.1592 |
| clean | bool16 | loads | 407.83 | 381.49 | 1.0698 | 457/606 | 2.5755 | 1.2723 |
| clean | bool16 | dumps | 146.45 | 144.96 | 1.0089 | 391/606 | 5.3567 | 2.4253 |
| clean | null16 | loads | 383.41 | 377.08 | 1.02 | 397/606 | 2.4934 | 1.2489 |
| clean | null16 | dumps | 144.97 | 143.26 | 1.0119 | 392/606 | 5.4439 | 2.3285 |
| clean | rows | loads | 1426.46 | 1400.57 | 1.0212 | 437/606 | 1.8348 | 1.4971 |
| clean | rows | dumps | 510.96 | 508.59 | 1.0038 | 348/606 | 5.4035 | 2.7917 |
| clean | mixed | loads | 577.81 | 579.26 | 0.9976 | 292/606 | 0.9195 | 0.3841 |
| clean | mixed | dumps | 608.44 | 612.28 | 0.9978 | 279/606 | 0.8838 | 0.2782 |
| clean | range999 | loads | 3956.62 | 3942.43 | 1.0012 | 327/606 | 1.7442 | 1.861 |
| clean | range999 | dumps | 1253.97 | 1255.5 | 0.9999 | 301/606 | 8.5579 | 3.5508 |
| clean | signed | loads | 3404.23 | 3400.84 | 0.998 | 291/606 | 1.5108 | 1.3732 |
| clean | signed | dumps | 1152.16 | 1150.74 | 1.0033 | 358/606 | 4.2906 | 1.9884 |
| clean | wide | loads | 1939.1 | 1943.09 | 0.9991 | 299/606 | 1.4216 | 1.2697 |
| clean | wide | dumps | 679.76 | 683.1 | 0.9959 | 277/606 | 2.6448 | 1.3934 |
| clean | fallback | loads | 1390.44 | 1390.23 | 1.0014 | 320/606 | 0.9261 | 0.7963 |
| clean | fallback | dumps | 1700.31 | 1700.52 | 1.0 | 304/606 | 0.9671 | 0.3395 |
| clean | bytes999 | loads | 3702.55 | 3701.35 | 1.0013 | 314/606 | 1.7743 | 1.8643 |
| clean | bytes999 | dumps | 1093.35 | 1094.95 | 1.0008 | 311/606 | 9.8303 | 3.2564 |

The small record still trails msgspec in the short paired measurements. Fixed ASCII keys sometimes place Psyco3 ahead. The longer fixed runs covered 12 hash seeds with 51 pairs per seed. Eight of those 12 medians favored Psyco3 for the ASCII case. In the separate low-contention control with rotating values only 145 of 306 pairs favored it. No robust new crossover is inferred. Pressure on repeated shapes and nested fallback can cost time. See the pressure, guard and objects groups for both directions. The output tables retain negative observations.

## Startup and plan creation

| Clean rebuild | Operation | Unit | Tested | Base | Paired ratio |
| --- | --- | --- | ---: | ---: | ---: |
| richards | Richards-controls | cpu_ns | 79081205.0 | 79737377.0 | 1.0262 |
| richards_super | Richards-controls | cpu_ns | 56976872.0 | 56994123.0 | 0.999 |
| first | cold-plan | dumps_wall_ns | 1085.0 | 1107.0 | 0.952 |
| first | cold-plan | loads_wall_ns | 806.0 | 695.0 | 0.9707 |
| plan-install | cold-plan | dumps_wall_ns | 1665.0 | 1794.0 | 1.0194 |
| plan-install | cold-plan | loads_wall_ns | 1049.0 | 1045.0 | 0.9794 |
| first | restart | wall_us | 29505.92 | 29369.05 | 1.0196 |
| import | restart | wall_us | 21199.49 | 21615.61 | 0.9813 |
| startup | restart | wall_us | 18314.59 | 18290.76 | 0.9903 |
| stdlib | restart | wall_us | 32173.34 | 31953.52 | 0.9769 |

The measured anonymous executable mappings for two plans fell from 16 to 8 KiB at 128 slots and from 24 to 16 KiB at 256 slots. The 272-slot case used fallback. File size and mapped executable bytes are separate metrics.

## Coverage

| Phase | Comparator | Workloads | Faster medians | Geometric mean |
| --- | --- | ---: | ---: | ---: |
| ready | base | 97 | 39 | 0.97667 |
| ready | CPython | 97 | 26 | 0.90309 |
| clean | base | 97 | 47 | 0.96436 |
| clean | CPython | 97 | 37 | 0.91551 |
| integrated | base | 9 | 4 | 0.88476 |
| integrated | CPython | 9 | 5 | 1.37199 |

The matched pyperformance screen used five rounds for nine workloads and two for the remaining 88. Parallel execution introduces contention. Individual medians and per-workload ratios are in coverage.csv. Repeated runs of the nine priority cases are separate from that screen. Short runs have low power. The core extension's text section matches the base. Only the pickle extension changed. The suite does not establish a general speedup.

The broad screen has 14 engine configurations and the thread screen has 11. The serialization screen launched 18 runners including format adapters. See warmed.csv.gz for warmed measurements. Jython 2.7.5 used OpenJDK 21.0.13.1 with -XX:ActiveProcessorCount=1 -Xmx1g -Dpython.cachedir.skip=true and protocol 2 for compatible data. Python 3-only cases are unsupported there. GraalPy Oracle Native 25.6.5.1 is a separate runtime. Cold process data, sampled peak RSS, warmup, steady-state and compiler adapters are separate. Prebuilt compiler adapters were reused. Fresh compiler costs, full Python 3 parity on Jython, and Cinex were not measured. A compatible Cinex runtime was not identified. Untested competitors count as missing.

## Reproduction

Run `python3 replay.py` with CPython 3.12.16 in this folder to reconstruct and check the three main tables byte for byte. Each raw JSON gzip maps relative filenames to text. drivers.json.gz contains the scripts and experimental diffs. Environment roots have been normalized. Restore the indicated builds and dependencies before a fresh run. Use the competition harness in the parent history tree with the same CPU affinity and parameters as the included scripts. The machine, versions, hashes, GC policy in the scripts and ledger completion times in meta.json describe this run. Individual sample ages within a ledger are unknown.

The paired table contains two-sided unadjusted sign tests. The timings table gives medians, median absolute deviation, p95, dispersion and ranks within comparable groups. The geomeans table covers common cases. regressions.csv lists paired slowdowns. See exceptions.csv for failed runs. Short startup trials and warmed throughputs are separate. Detailed raw outputs include all isolated screens. Only the ready and clean phases represent PR 58. The trial phase examines integer argument conversion on top of the merge and does not belong to the release.

## Integer arguments in PR 59

The guarded phase is bfd7e5f4c8014d8f42ff242fd3c5cf480ab122d6. The integrated phase is b528bc132081b0dc0a79e830f27c23a48f4a0b2f. Both have tree 53273dfc1ad789b02f3d18d6598dd188bf5290ca. Here base and merged denote 03efa05e. The published entry is still 1.7.0a8. Earlier phases trial and wide were held. The integrated row in the coverage table covers only the nine priority cases. The 97-workload rows cover PR 58.

All positions call the same addition with fixed arguments. Each series uses a persistent process per engine, pinned to the same CPU and scheduled in random order. The main comparison has five seeds on CPU 8. The boundary series has three seeds on CPU 6. The fallback observation for 2**85 varies between series. The focus measurements repeat five broader workloads for 11 rounds.

| Phase | Case | Tested CPU ns | Base CPU ns | Paired ratio | Faster pairs | Published ratio | CPython ratio |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| guarded | trial-add/float | 68.26 | 69.37 | 1.0168 | 309/505 | 1.0166 | 0.83 |
| guarded | trial-add/float-int | 159.37 | 163.7 | 1.0278 | 343/505 | 1.0088 | 0.3937 |
| guarded | trial-add/mixed | 81.71 | 86.12 | 1.0536 | 404/505 | 1.0773 | 0.9512 |
| guarded | trial-add/negative | 82.73 | 90.67 | 1.0955 | 449/505 | 1.1104 | 0.9545 |
| guarded | trial-add/overflow | 196.0 | 191.95 | 0.9803 | 172/505 | 0.9705 | 0.4028 |
| guarded | trial-add/positive | 81.93 | 90.78 | 1.1106 | 465/505 | 1.1179 | 0.93 |
| guarded | trial-add/small | 65.16 | 66.37 | 1.0216 | 314/505 | 1.0195 | 0.81 |
| guarded | trial-add/three | 84.27 | 94.04 | 1.1142 | 454/505 | 1.1368 | 0.912 |
| guarded | boundary-add/above | 89.7 | 98.72 | 1.0712 | 194/303 | 1.0036 | 0.4849 |
| guarded | boundary-add/below | 92.78 | 104.85 | 1.0763 | 195/303 | 0.9952 | 0.4967 |
| guarded | boundary-add/float | 38.01 | 38.96 | 1.0172 | 169/303 | 1.0095 | 0.8239 |
| guarded | boundary-add/four | 83.47 | 101.75 | 1.1692 | 248/303 | 1.0873 | 0.5305 |
| guarded | boundary-add/huge | 88.79 | 105.65 | 1.128 | 227/303 | 1.0648 | 0.5156 |
| guarded | boundary-add/max | 46.53 | 49.69 | 1.0695 | 214/303 | 1.0691 | 0.9579 |
| guarded | boundary-add/min | 49.2 | 50.37 | 1.012 | 172/303 | 1.0241 | 0.9064 |
| guarded | boundary-add/overflow | 90.35 | 98.88 | 1.0721 | 183/303 | 1.0207 | 0.4996 |
| guarded | boundary-add/small | 36.31 | 36.39 | 1.0182 | 171/303 | 1.0241 | 0.7897 |
| guarded | boundary-add/three | 47.74 | 53.22 | 1.1164 | 231/303 | 1.1164 | 0.921 |
| guarded | boundary-add/two | 45.09 | 47.68 | 1.0679 | 212/303 | 1.0653 | 0.9682 |
| integrated | trial-add/float | 68.59 | 70.11 | 1.0207 | 313/505 | 1.0199 | 0.8312 |
| integrated | trial-add/float-int | 162.42 | 166.9 | 1.0314 | 337/505 | 1.0086 | 0.3933 |
| integrated | trial-add/mixed | 82.74 | 87.76 | 1.059 | 379/505 | 1.0812 | 0.9507 |
| integrated | trial-add/negative | 83.65 | 92.51 | 1.1036 | 425/505 | 1.1092 | 0.958 |
| integrated | trial-add/overflow | 195.9 | 195.56 | 0.9892 | 220/505 | 0.9771 | 0.4059 |
| integrated | trial-add/positive | 83.0 | 92.05 | 1.1052 | 430/505 | 1.113 | 0.9336 |
| integrated | trial-add/small | 65.71 | 66.86 | 1.0185 | 300/505 | 1.0211 | 0.812 |
| integrated | trial-add/three | 85.42 | 95.32 | 1.1161 | 435/505 | 1.1272 | 0.9189 |
| integrated | boundary-add/above | 92.3 | 90.33 | 0.9848 | 130/303 | 0.9758 | 0.4716 |
| integrated | boundary-add/below | 92.7 | 93.93 | 1.0064 | 155/303 | 0.9857 | 0.4901 |
| integrated | boundary-add/float | 38.83 | 39.7 | 1.0254 | 180/303 | 1.0135 | 0.8164 |
| integrated | boundary-add/four | 83.97 | 90.3 | 1.0763 | 231/303 | 1.0708 | 0.5219 |
| integrated | boundary-add/huge | 89.93 | 94.38 | 1.0535 | 212/303 | 1.0578 | 0.5133 |
| integrated | boundary-add/max | 47.98 | 51.01 | 1.0587 | 217/303 | 1.0596 | 0.9495 |
| integrated | boundary-add/min | 49.12 | 51.87 | 1.0287 | 190/303 | 1.0185 | 0.9138 |
| integrated | boundary-add/overflow | 91.58 | 90.8 | 0.9959 | 148/303 | 1.0055 | 0.4912 |
| integrated | boundary-add/small | 36.49 | 37.5 | 1.0299 | 185/303 | 1.0338 | 0.8087 |
| integrated | boundary-add/three | 47.45 | 52.34 | 1.1024 | 227/303 | 1.1007 | 0.915 |
| integrated | boundary-add/two | 45.95 | 47.87 | 1.0546 | 206/303 | 1.066 | 0.9531 |

### Compatibility

Both integrated builds passed the CPython 3.15.3 regression run with 245760 arithmetic outcomes, 1372 predicate comparisons, 20000 serialization comparisons and 1310 upstream pickle tests including 60 skips per build. The integer build also passed 144600 integer outcomes and 3240 trace or profile comparisons. Both used 252 additional division event checks. The PR 59 code is limited to CPython 3.15 GIL builds with the inline backend. The two-digit path covers both supported digit widths. The three-digit path requires 30-bit digits. The 15-bit layout was not run. The size guard preserves checked handling of INT64_MIN and non-argument constants.

The broad comparison distinguishes specialized adapters from general runtimes. Rankings are restricted to measured cases. These changes have not established a new reproducible lead over a competitor warranting a release.

### Post-merge check of short pickle measurements

The initial nine-case sample used three loops. A second experiment on the same CPU repeated five pickle workloads with 200 loops per value and 11 randomized rounds, retaining both experiments separately. The following paired ratios compare b528bc13 with 03efa05e and with CPython. All units are wall time. One round consists of the median of three values after one warmup. Individual rounds can be noisy.

| Workload | 3 loops vs base | 200 loops vs base | Faster pairs vs base | 200 loops vs CPython |
| --- | ---: | ---: | ---: | ---: |
| pickle | 0.845 | 0.9949 | 5/11 | 1.0193 |
| unpickle | 0.9197 | 0.9999 | 5/11 | 0.9976 |
| unpickle_list | 0.9907 | 0.9718 | 3/11 | 1.8475 |
| pickle_list | 1.0298 | 0.9791 | 4/11 | 8.3967 |
| pickle_dict | 0.9508 | 1.009 | 6/11 | 1.008 |
