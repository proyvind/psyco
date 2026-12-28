import os, subprocess, sys, json, itertools
os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
ps=[subprocess.Popen([sys.executable,'-BS','exact-d5050f7109ff6b4af329f119af0a6d0203e72242/source/benchmarks/binary_map.py']+(['--bind'] if v else []),env=dict(os.environ,PYTHONPATH=v),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) for v in ('ref','exact-d5050f7109ff6b4af329f119af0a6d0203e72242/site','')]
try:
 for n in range(36):
    for k in range(3):
        row=[0]*3
        for j in list(itertools.permutations(range(3)))[n%6]:
            print(k,file=ps[j].stdin,flush=True)
            row[j]=float(ps[j].stdout.readline())
        print(json.dumps([n,k,row]),flush=True)
finally:
 for p in ps:
    p.stdin.close()
    p.wait()
