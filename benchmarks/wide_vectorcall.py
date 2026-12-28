import sys,time,json
def inc(x):
    return x+1
if len(sys.argv)>1:
    import psyco
    psyco.bind(inc)
out=[]
for x in [3,2**42,2**61,-2**63,2**100]:
    xs=[x]*2048
    assert list(map(inc,xs))==[x+1]*2048
    t=time.perf_counter_ns()
    for _ in range(100):
        list(map(inc,xs))
    out.append((time.perf_counter_ns()-t)/204800)
print(json.dumps(out))
