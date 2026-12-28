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
    assert len(sites)==3
    ps=[]
    try:
        for site in map(os.path.abspath,sites):
            ps.append(subprocess.Popen([sys.executable,'-BS',__file__,src],env=dict(os.environ,BOUND=str(int(len(ps)<2)),PYTHONPATH=site+os.pathsep+os.environ['F'],PYTHONHASHSEED='81'),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
        for n,order in enumerate(list(itertools.permutations(range(3)))*6):
            row=[0]*3
            for j in order:
                print(n,file=ps[j].stdin,flush=True)
                row[j]=int(ps[j].stdout.readline())
            print(json.dumps(row),flush=True)
    finally:
        for p in ps:
            p.stdin.close()
            p.wait()
