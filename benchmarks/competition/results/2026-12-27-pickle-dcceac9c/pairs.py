"""Round-robin Python 3.15 pickle measurements. Arguments are named site directories."""
import json, os, sys, time, subprocess, random, statistics, resource, gc, tracemalloc
def worker():
    import _pickle, pickle
    if sys.argv[2] != 'CPython':
        import psyco
    rows = [{'id':i, 'price':i/3., 'ok':True} for i in range(24)]
    objects = {'pickle_list':[[list(range(10)), list(range(10))] for _ in range(10)],
               'nested':{'items':rows,'misc':[None, (b'abc', 2**80), -0.0]},
               'multiframe':[b'x'*70000,rows,list(range(18000))],
               'records':rows}
    tasks={}
    for name,x in objects.items():
        b = _pickle.dumps(x,5)
        assert pickle.dumps(x,5)==b and pickle.loads(b)==x
        for op,arg in [('dumps',(x,5)),('loads',(b,))]:
            tasks[name+'/'+op]=(getattr(pickle,op), arg, 12 if name=='multiframe' else 1200)
    for line in sys.stdin:
        key=line.strip()
        f,args,n=tasks[key]
        gc.disable()
        cpu=time.process_time_ns()
        t=time.perf_counter_ns()
        for i in range(n):
            f(*args)
        wall=time.perf_counter_ns()-t
        cpu=time.process_time_ns()-cpu
        gc.enable()
        tracemalloc.start()
        result=f(*args)
        current,peak=tracemalloc.get_traced_memory()
        tracemalloc.stop()
        del result
        print(json.dumps(dict(loops=n,wall_ns=wall/n,cpu_ns=cpu/n,live_bytes=current,peak_bytes=peak,
                              peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)),flush=True)
def main():
    os.sched_setaffinity(0,{4})
    rng=random.Random(766)
    children={}
    try:
        for spec in sys.argv[1:]:
            name,path=spec.split('=',1)
            children[name]=subprocess.Popen([sys.executable,'-S',__file__,'--worker',name],env=dict(os.environ,PYTHONHASHSEED='1',PYTHON_JIT='0',PYTHONPATH=path),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        tasks=[case+'/'+op for case in ['pickle_list','nested','multiframe','records'] for op in ('loads','dumps')]
        for i in range(-2,21):
            rng.shuffle(tasks)
            for key in tasks:
                order=list(children)
                rng.shuffle(order)
                for name in order:
                    p=children[name]
                    print(key,file=p.stdin,flush=True)
                    data=json.loads(p.stdout.readline())
                    print(json.dumps(dict(engine=name,case=key,round=i,**data)),flush=True)
    finally:
        for p in children.values():
            p.stdin.close()
            p.wait(timeout=8)
if __name__=='__main__':
    if sys.argv[1]=='--worker':worker()
    else:main()
