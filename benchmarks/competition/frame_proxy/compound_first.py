"""Time import through first checked proxy result for each expression separately."""
import json
import os
from pathlib import Path
import random
import sys
from run import execute, install_shutdown_handler

WORKER = """
import sys,time
fn = eval('lambda x,y,z: ' + sys.argv[1])
start = time.perf_counter_ns()
import psyco
after_import = time.perf_counter_ns()
p = psyco.proxy(fn)
after_creation = time.perf_counter_ns()
answer = p(9, 2, 4)
end = time.perf_counter_ns()
print(answer, end-start, after_import-start, after_creation-after_import, end-after_creation,
      int('dis' in sys.modules))
"""

def main(folder):
    sites = json.loads((folder / "cold-engines.json").read_text())
    names = ["Integrated devel PGO", "Tested PGO"]
    cases = {"x*y+z":22, "x*y-z":14, "(x+y)/z":2.75, "(x-y)/z":1.75, "x*y/z":4.5, "x+y*z":17, "x*z-y":34}
    rng = random.Random(27122026)
    with (folder/"compound-first.jsonl").open("x") as output:
        for i in range(20):
            order = list(cases)
            rng.shuffle(order)
            for case in order:
                for name in (names if i%2 else reversed(names)):
                    env = dict(os.environ, PYTHONPATH=sites[name], PYTHONHASHSEED="1", PYTHON_JIT="0")
                    row = execute([sys.executable, "-S", "-c", WORKER, case], env, folder, 2, 10)
                    assert row["rc"] == 0, row
                    answer, *times = row.pop("stdout").split()
                    assert float(answer) == cases[case]
                    row.update(zip(("first_ns","import_ns","create_ns","run_ns","dis"),map(int,times)))
                    if name == names[1]:
                        assert row["dis"] == int(case in ("x+y*z","x*z-y"))
                    row.update(engine=name, case=case, result=answer, round=i+1)
                    row.pop("stderr")
                    print(json.dumps(row),file=output,flush=True)

if __name__ == "__main__":
    install_shutdown_handler()
    main(Path(sys.argv[1]).resolve())
