import pyperf,time; pyperf.perf_counter=time.process_time
import glob, importlib.util as iu, statistics as st, types,json,runpy,random,sys
import psyco._pickle_fast as jit
spec=iu.spec_from_file_location('prior._pickle_fast',glob.glob('run/psite-tramp-post/psyco/_pickle_fast*.so')[0])
prev=iu.module_from_spec(spec)
spec.loader.exec_module(prev)
m=runpy.run_path('deps/p315/pyperformance/data-files/benchmarks/bm_pickle/run_benchmark.py')
rng=random.Random(4); opts=types.SimpleNamespace(protocol=5)
for name in ('pickle','unpickle','pickle_dict','pickle_list','unpickle_list'):
 f=m['bench_'+name]
 ts=[]
 for i in range(54):
  p=[0,0]
  for j in (i%2,1-i%2):
   p[j]=f(24,(prev,jit)[j],opts)
  if i>2:ts.append(p)
 print(json.dumps(dict(case=name,pairs=ts,median_ratio=st.median(x/y for x,y in ts),wins=sum(x>y for x,y in ts))),flush=True)
