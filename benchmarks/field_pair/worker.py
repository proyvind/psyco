import sys,time
class Row: pass
rows=[Row() for _ in range(256)]
for i,x in enumerate(rows):
    x.a,x.b,x.c=bool(i&1),bool(i&2),bool(i&4)
ops=[lambda x:x.a,lambda x:x.a and x.b,lambda x:not x.a or x.b,lambda x:x.a or not x.b,lambda x:x.a and x.b and x.c]
expected=[list(map(fn,rows)) for fn in ops]
if '--bind' in sys.argv:
    import psyco
    for fn in ops: psyco.bind(fn)
for line in sys.stdin:
    k=int(line)
    fn=ops[k]
    assert list(map(fn,rows))==expected[k]
    t=time.process_time_ns()
    for _ in range(512): result=list(map(fn,rows))
    dt=time.process_time_ns()-t
    assert result==expected[k]
    print(dt/131072,flush=True)
