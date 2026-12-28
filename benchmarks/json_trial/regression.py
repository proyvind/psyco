import sys
import timeit,json,trial,statistics,random
rng=random.Random(19)
for x in [list(range(512)),{'id':7,'price':2.25,'ok':True},'a"b\\c\n'*2048]:
    assert trial.dumps(x)==json.dumps(x)
    a=[[],[]]
    for j in range(63):
        for i in rng.sample(range(2),2):
            a[i].append(timeit.timeit('f(x)',globals=dict(f=[json.dumps,trial.dumps][i],x=x),number=128)*1e6/128)
    print(type(x).__name__,*map(statistics.median,a))
import subprocess
subprocess.run([sys.executable,'-c','import sys,json;sys.modules["_sparse"]=None;import trial;assert trial.dumps is json.dumps'],check=True)
print("missing extension fallback passed")
