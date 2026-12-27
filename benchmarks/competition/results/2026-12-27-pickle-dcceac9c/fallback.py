"""Paired CPU and wall samples on the CPython fallback path."""
import json,time,_pickle,random,statistics as stats,gc,sys,importlib.util as iu
def get(path):
 spec=iu.spec_from_file_location('test._pickle_fast',path)
 m=iu.module_from_spec(spec)
 spec.loader.exec_module(m)
 return m
engines=[_pickle]+[get(x) for x in sys.argv[1:]]
rows=[{'id':i,'price':i/3.,'ok':True} for i in range(24)]
rng=random.Random(68)
gc.disable()
for label,x,n in [('nested',{'rows':rows,'other':[None,(b'abc',2**80),-0.]},1200),('large',[b'x'*70000,rows,list(range(18000))],12)]:
 b=_pickle.dumps(x,5)
 for e in engines:assert e.loads(b)==x and e.dumps(x,5)==b
 for op,args in [('loads',(b,)),('dumps',(x,5))]:
  samples=[]
  for i in range(45):
   result=[None]*len(engines)
   for k in rng.sample(range(len(engines)),len(engines)):
    f=getattr(engines[k],op)
    c=time.process_time_ns()
    t=time.perf_counter_ns()
    for _ in range(n): f(*args)
    result[k]=[(time.process_time_ns()-c)/n,(time.perf_counter_ns()-t)/n]
   if i>=4:samples.append(result)
  print(json.dumps(dict(workload=label,op=op,n=n,samples=samples,ratio=[stats.median(x[0][0]/x[k][0] for x in samples) for k in range(1,len(engines))],wins=[sum(x[0][0]>x[k][0] for x in samples) for k in range(1,len(engines))])),flush=True)
