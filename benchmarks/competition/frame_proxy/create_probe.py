import json, time, psyco
class C:
    def ratio(self, a, *, b):
        return a/b
c=C()
make=psyco.proxy
result={}
for k,fn in [('method',c.ratio),('function',C.ratio)]:
    for i in range(1500):
        p=make(fn)
    times=[]
    for batch in range(7):
        start=time.perf_counter_ns()
        for i in range(4000):
            p=make(fn)
        times.append((time.perf_counter_ns()-start)/4000)
        if k=='method':
            assert p.__self__ is c and psyco.unproxy(p).__func__ is C.ratio and p(-7,b=2.0)==-3.5
        else:
            assert psyco.unproxy(p) is C.ratio and p(c,-7,b=2.0)==-3.5
    result[k]=times
print(json.dumps(result))
