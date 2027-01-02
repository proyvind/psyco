"""Interleave fresh Richards processes and compare checked scheduler counts."""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from time import perf_counter_ns, process_time_ns
from types import ModuleType

WORKLOADS = ("richards", "richards_super")

def worker(source, mode, diagnostic):
    wall_start, cpu_start = perf_counter_ns(), process_time_ns()
    mod = ModuleType("richards_probe")
    mod.__file__ = str(source)
    sys.modules[mod.__name__] = mod
    if mode == "psyco":
        import psyco
        psyco.profile(module=mod)
        if diagnostic:
            psyco._psyco._diagnostics(True)
    elif os.environ.get("PYTHON_JIT") == "1" and not sys._jit.is_enabled():
        raise RuntimeError("CPython JIT unavailable")
    exec(compile(source.read_bytes(), str(source), "exec"), vars(mod))
    instance = mod.Richards()
    first_start, first_cpu = perf_counter_ns(), process_time_ns()
    assert instance.run(1) is True
    result = dict(first_work_cpu_ns=process_time_ns()-first_cpu,
                  first_work_wall_ns=perf_counter_ns()-first_start,
                  first_result_cpu_ns=process_time_ns()-cpu_start,
                  first_result_wall_ns=perf_counter_ns()-wall_start)
    if mode == "psyco" and diagnostic:
        result["diagnostics"] = psyco._psyco._diagnostics(False)
    start = process_time_ns()
    for _ in range(2):
        assert instance.run(1) is True
    result["warm_cpu_ns_per_run"] = (process_time_ns()-start)/2
    print(json.dumps(result))

def matrix(benchmarks, config, rounds, diagnostic):
    rng = random.Random(419824)
    engines = json.loads(config.read_text())
    jobs = [(work, engine) for work in WORKLOADS for engine in engines]
    for i in range(rounds):
        for work, engine in rng.sample(jobs, len(jobs)):
            cfg = engines[engine]
            env = dict(os.environ, PYTHONHASHSEED="81", PYTHONPATH=cfg["pythonpath"],
                       PYTHON_JIT=str(cfg.get("jit", 0)))
            run = [sys.executable, "-B", "-S", __file__, "--worker",
                   str(benchmarks/("bm_"+work)/"run_benchmark.py"), cfg["mode"], str(int(diagnostic))]
            before = perf_counter_ns()
            result = subprocess.run(run, env=env, check=True, text=True, capture_output=True, timeout=25)
            print(json.dumps(dict(workload=work, engine=engine, round=i+1,
                                  process_wall_ns=perf_counter_ns()-before, **json.loads(result.stdout))), flush=True)

if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        worker(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
    else:
        matrix(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), len(sys.argv)>4)
