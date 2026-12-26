"""Compare portable Python dispatchers in one interpreter and native build.

Pass a trusted portable_api.py from the prior checkout as the first argument.
Run under the candidate wheel with external CPU-affinity controls.
"""

import json
from pathlib import Path
import sys
from timeit import Timer
import types

import psyco
from psyco import portable_api

old = types.ModuleType("psyco._previous_portable_api")
old.__package__ = "psyco"
source = Path(sys.argv[1])
exec(compile(source.read_bytes(), str(source), "exec"), old.__dict__)

def ratio(x, y):
    return x / y

def twelve(a,b,c,d,e,f,g,h,i,j,k,l):
    return a + b * 2 + c * 3 + d + e + f + g + h + i + j + k + l

for name, fn, call in (
    ("positional", ratio, "f(9,2)"),
    ("keyword", twelve, "f(a=1,b=2,c=3,d=4,e=5,f=6,g=7,h=8,i=9,j=10,k=11,l=12)"),
):
    targets={k:m.proxy(fn) for k,m in (("previous",old),("candidate",portable_api))}
    want=eval(call,{"f":fn})
    for target in targets.values():
        before=psyco._psyco.native_stats()[1]
        assert eval(call,{"f":target})==want
        assert psyco._psyco.native_stats()[1]>before
    timers={k:Timer(call,globals={"f":f}) for k,f in targets.items()}
    for t in timers.values():t.timeit(number=12000)
    for i in range(11):
        order=("previous","candidate") if i%2==0 else ("candidate","previous")
        timings={k:timers[k].timeit(number=65000)/65000 for k in order}
        print(json.dumps(dict(runtime=sys.version.split()[0],workload=name,round=i+1,
                              previous_seconds=timings["previous"],candidate_seconds=timings["candidate"])),flush=True)
