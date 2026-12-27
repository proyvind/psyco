import sys
import importlib.util, gc, json, time
from pathlib import Path
from psyco import frame
root=Path(__file__).parent
spec=importlib.util.spec_from_file_location('psyco.creation_pilot',Path(sys.argv[1]))
variant=importlib.util.module_from_spec(spec)
spec.loader.exec_module(variant)
class C:
    def ratio(self,a,*,b):
        return a/b
obj=C()
def batch(api,fn,n):
    make=api.proxy
    start=time.perf_counter_ns()
    for i in range(n):
        p=make(fn)
    elapsed=time.perf_counter_ns()-start
    if fn is C.ratio:
        assert api.unproxy(p) is fn and p(obj,-7,b=2.0)==-3.5
    else:
        assert api.unproxy(p).__self__ is obj and p(-7,b=2.0)==-3.5
    return elapsed/n
for fn in (obj.ratio,C.ratio):
    for api in (frame,variant):
        batch(api,fn,3000)
gc.collect()
with (Path(sys.argv[2])).open('x') as out:
    for i in range(80):
        for name,fn in [('method',obj.ratio),('function',C.ratio)]:
            seq=[('integrated',frame),('tested',variant)]
            if i%2: seq.reverse()
            samples={label:batch(api,fn,5000) for label,api in seq}
            print(json.dumps(dict(case=name,round=i+1,samples_ns=samples)),file=out)
assert not frame._originals and not variant._originals
