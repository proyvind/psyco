# Psyco3 single-field pickle dictionaries

This round adds canonical protocol 4/5 single-field dictionaries to the existing guarded native graph path. The matching path validates all fixed bytes and reconstructs new keys. Unsupported shapes and alternate layouts use CPython pickle.

The direct codec tables use nanoseconds of thread CPU time per operation; the pyperformance table uses seconds. Tests compare bytes, values, identity, and upstream behavior. MessagePack is ranked in a separate format group. The portable warm runner retains protocol 2 measurements for Jython. The general runtime table separates interpreters and specialized AOT/JIT compilers. The raw archives retain flags, timing samples, RSS when observed, machine paths rewritten as replay placeholders, and version and correctness metadata. The full pyperformance grid is a fixed-loop screen. A one-round apparent lead is not treated as a release trigger.

In pyperformance and runtime data, Tested PGO is the reviewed candidate tree and Integrated devel PGO refers to the pre-merge baseline at 2c9d5c4a. The integrated-pair data uses the clean post-merge build at 1dd0f7e1. Mako and SQLAlchemy imperative were repeated across all three engines with shared dependency paths after the first run exposed mismatched paths. Both attempts are retained in the suite archive.
