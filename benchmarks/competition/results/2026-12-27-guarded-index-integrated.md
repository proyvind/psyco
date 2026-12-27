# Post-merge Richards lookup verification

Built and installed integrated `99ca0afbcf56b4f345f69309504bd756e7d8056f` in a clean external worktree on 27 December 2026. CPython 3.15.3 PGO passed all 63 regression entries, 245,760 arithmetic and proxy comparisons, and 1,372 field predicate comparisons.

Cold Richards lookup setup plus first result fell from 5.229 ms to 3.817 ms against the previous integrated PGO build. The median paired speedup was 1.438× over 25 runs. All 25 pairs favored the new build. The previous build loaded `dis` in every run. The new build completed the native lookup without loading it.

The 42-process integrated grid covers Richards, small ratio, keyword dispatch, bit operations, float loops and mixed arithmetic with a negative divisor. All reported outputs agreed with CPython. Nine additional interleaved rounds did not reproduce the slowdowns flagged by the first grid for small ratio, keyword dispatch and mixed negative-divisor arithmetic. Median paired ratios on those controls were 1.095×, 1.038× and 1.053×, respectively. The same-binary Python-module overlay gave 1.015×, 1.046× and 1.017× under the same control. The short control grids support no broad throughput conclusion or new release.

- [Integrated benchmark matrix and verified conditions](2026-12-27-guarded-index-integrated.json)
- [Raw integrated measurements](2026-12-27-guarded-index-integrated-raw.json.gz)
- [Candidate protocol and previous measurements](2026-12-27-guarded-index.md)
- [Full manifest coverage history](2026-12-27-pr34-manifest-followup.md)
