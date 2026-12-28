import ast, json, statistics, timeit, random, sys, tracemalloc
from pathlib import Path
import msgspec, orjson
print(sys.version,orjson.__version__,msgspec.__version__)
cases={}
for fname in ['pickle_graph','pickle_matrix']:
    ns={}
    for node in ast.parse((Path(__file__).resolve().parent.parent / (fname+'.py')).read_text()).body:
        if isinstance(node,ast.Assign) and getattr(node.targets[0],'id','') in ('row','cases'):
            exec(compile(ast.Module([node],[]),fname,'exec'),ns)
    cases.update(dict(ns['cases']))
cases['article']='Normal plain text with commas, spaces and numbers 123. '*500
cases['late_quote']=cases['article']+'"'
cases["nested_ascii"]={"body":"abc"*1800+"\n"}
def compact(x):
    return json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()
engines={'stdlib':(json.dumps,json.loads),'utf8':(compact,json.loads),'orjson':(orjson.dumps,orjson.loads),'msgspec':(msgspec.json.encode,msgspec.json.decode)}
import trial
if not trial.enabled: raise RuntimeError('native trial unavailable')
engines["proto"]=(trial.dumps,json.loads)
rng=random.Random(766)
with open(sys.argv[1],'w') as out:
    for name,x in cases.items():
        wire=compact(x)
        timers={}
        for key,(enc,dec) in engines.items():
            data=enc(x)
            if json.loads(data)!=x or dec(wire)!=x or dec(data)!=x: raise ValueError(name)
            if key=='proto' and data!=json.dumps(x): raise ValueError(name)
            for op,f,arg in [('encode',enc,x),('decode',dec,wire)]:
                if key=='proto' and op=='decode': continue
                size=len(wire) if op=='decode' else len(data.encode() if isinstance(data,str) else data)
                t=timeit.Timer('f(arg)',globals={'f':f,'arg':arg})
                n=max(3,min(256,int(.002/max(t.timeit(8),1e-9))))
                t.timeit(n)
                tracemalloc.start()
                f(arg)
                peak=tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
                timers[key,op]=t,n,[],size,peak
        order=list(timers)
        for _ in range(21):
            rng.shuffle(order)
            for k in order:
                t,n,a,_,_=timers[k]
                a.append(t.timeit(n)*1e6/n)
        for (key,op),(_,n,a,size,peak) in timers.items():
            m=statistics.median(a)
            print(json.dumps(dict(case=name,engine=key,op=op,us=a,median=m,p95=sorted(a)[19],loops=n,size=size,MBps=size/m,ops=1e6/m,python_peak=peak)),file=out)
        print()
