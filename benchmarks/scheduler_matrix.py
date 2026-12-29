"""Pass bm_*/run_benchmark.py, current, candidate and previous site directories, then three /nonexistent placeholders. Set F to pyperf site, PYPY to PyPy executable, REVERSE=1 for reversed order."""
import os,sys,json,itertools,subprocess,statistics as st,time
from pathlib import Path
if __name__=='__main__' and len(sys.argv)==2:
    from types import ModuleType
    if os.environ["BOUND"]=="1": import psyco
    mod=ModuleType('richards_probe')
    mod.__file__=sys.argv[1]
    sys.modules[mod.__name__]=mod
    if os.environ["BOUND"]=="1": psyco.profile(module=mod)
    exec(compile(Path(mod.__file__).read_bytes(),mod.__file__,'exec'),vars(mod))
    r=mod.Richards()
    for line in sys.stdin:
        start=time.process_time_ns()
        if r.run(1) is not True:
            raise RuntimeError('scheduler counts')
        print(time.process_time_ns()-start,flush=True)
else:
    os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
    src=sys.argv[1]
    sites=sys.argv[2:]
    assert len(sites)==6
    ps=[]
    try:
        for site in map(os.path.abspath,sites):
            ps.append(subprocess.Popen([os.environ["PYPY"] if len(ps)==5 else sys.executable,'-BS',__file__,src],env=dict(os.environ,PYTHON_JIT=str(int(len(ps)==4)),BOUND=str(int(len(ps)<3)),PYTHONPATH=site+os.pathsep+os.environ['F'],PYTHONHASHSEED='81'),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
        for n in range(36):
            step = -1 if os.environ.get("REVERSE") == "1" else 1
            order = [(n + step * i) % 6 for i in range(6)]
            row=[0]*6
            for j in order:
                print(n,file=ps[j].stdin,flush=True)
                row[j]=int(ps[j].stdout.readline())
            print(json.dumps(row),flush=True)
    finally:
        for p in ps:
            p.stdin.close()
            p.wait()
