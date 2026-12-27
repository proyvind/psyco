"""Compare two isolated builds of the pickle extension and CPython."""
import gc,sys,os,time,json,importlib.util,statistics,random,_pickle
def load(path):
    spec=importlib.util.spec_from_file_location("prior._pickle_fast",path)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
base,new=map(load,sys.argv[1:3])
rng=random.Random(46)
gc.disable()
for n in (2,8,24,64,-64,0):
    items=[{"id":i,"val":i/7,"ok":True} for i in range(abs(n))]
    if n<0:items=items[:8]*8
    if n==0:items={"id":7,"val":3.5,"ok":True}
    b=_pickle.dumps(items,5)
    for m in (base,new):
        for _ in range(64):
            assert m.dumps(items,5)==b and m.loads(b)==items
    for name in ('dumps','loads'):
        args=(items,5) if name=='dumps' else (b,)
        funcs=[getattr(m,name) for m in (base,new,_pickle)]
        loops=480 if abs(n)>=24 else 2400
        pairs=[]
        before=[m._graph_stats() for m in (base,new)]
        for t in range(35):
            p=[None]*3
            for i in rng.sample(range(3),3):
                f=funcs[i]
                c=time.process_time_ns()
                w=time.perf_counter_ns()
                for _ in range(loops):f(*args)
                elapsed=time.perf_counter_ns()-w
                p[i]=((time.process_time_ns()-c)/loops,elapsed/loops)
            if t>=4:pairs.append(p)
        after=[m._graph_stats() for m in (base,new)]
        hits=[a[1+(name=='loads')]-b[1+(name=='loads')] for a,b in zip(after,before)]
        assert hits==[loops*35]*2,hits
        ratios=[a[0]/b[0] for a,b,c in pairs]
        print(json.dumps(dict(rows=n,op=name,loops=loops,hits=hits,ratio=statistics.median(ratios),wins=sum(x>1 for x in ratios),samples=pairs)),flush=True)
