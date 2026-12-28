import sys, time, json, platform, resource

def inc(x):
    return x + 1

def pair(x, y):
    return x + y

if len(sys.argv)>1:
    import psyco
    psyco.bind(inc)
    psyco.bind(pair)
values = [sign*((hi<<60)+(mid<<30)+lo)
          for sign in (1,-1) for hi in (1,7,8,9,1<<30)
          for mid in (0,1,(1<<30)-1) for lo in (0,1,(1<<30)-1)]
for fn,args in [(inc,(values,)),(pair,(values,[1]*len(values))),(pair,([1]*len(values),values))]:
    assert list(map(fn,*args)) == [v+1 for v in values]
rows={}
for label,xs in [('small',[3]),('two',[2**42]),('three',[2**61]),('min',[-2**63]),('overflow',[2**100]),('mixed',values)]:
    xs=xs*(2048//len(xs))
    expected=[x+1 for x in xs]
    for _ in range(15):
        assert list(map(inc,xs))==expected
    c=time.process_time_ns()
    w=time.perf_counter_ns()
    for _ in range(150):
        result=list(map(inc,xs))
    rows[label]=[(time.process_time_ns()-c)/(150*len(xs)),(time.perf_counter_ns()-w)/(150*len(xs))]
    assert result==expected
print(json.dumps([platform.python_implementation(),platform.python_version(),rows,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss]))
