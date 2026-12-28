import trial,json
print('enabled',trial.enabled)
assert trial.enabled and trial.quote('x'*256)==json.dumps('x'*256)
def outcome(f,x,kw):
    try: return f(x,**kw)
    except Exception as e: return type(e),str(e)
n=0
for size in [0,1,255,256,257,287,288,289,4096]:
    for c in range(128):
        for pos in [0,31,32,size]:
            s='x'*min(pos,size)+chr(c)+'y'*max(0,size-pos)
            assert trial.dumps(s)==json.dumps(s)
            n+=1
a=[]
a.append(a)
for obj in [a,None,2**90,float('nan'),float('inf'),-0.0,{},[1],object(),'æ😃'*500,'\ud800','z'*400]:
    for kw in [{},{'ensure_ascii':False},{'allow_nan':False},{'indent':2},{'default':str},{'sort_keys':True}]:
        assert outcome(trial.dumps,obj,kw)==outcome(json.dumps,obj,kw)
        n+=1
print(n,'passed')
import random
rng=random.Random(82)
for flag in (False,True):
    dump=trial.bind((json.dumps,flag))
    for k in range(10000):
        size=rng.choice([255,256,257,319,320,321,4095,4096,4097])
        buf=bytearray(b'x'*size)
        for pos in rng.sample(range(size),rng.choice([0,1,2,32,63,64,65,90])):
            buf[pos]=rng.choice([*range(32),34,92,127])
        x=buf.decode()
        if dump(x)!=json.dumps(x): raise AssertionError((flag,k))
    assert dump(obj=x,ensure_ascii=False)==json.dumps(x,ensure_ascii=False)
print("20000 random comparisons + keyword checks passed",trial.features['byte_sum'])
for i in range(5000):
    v=rng.choice([True,None,False,2**90,-2**63,2**63-1,1e-9,-0.,rng.random(),float("nan"),"ø","a"*rng.randrange(8300)+"\t"])
    x=[{"field":v,"a":[i,-i]}]
    assert trial.dumps(x)==json.dumps(x)
for x in [{1:42},[a],[[[[[0]]]]],list(range(4000)),[object()],{"x":[1,2]},[float("inf")]]:
    for kw in [{},{"default":str},{"allow_nan":False},{"indent":1}]:
        assert outcome(trial.dumps,x,kw)==outcome(json.dumps,x,kw)
print("5028 container checks passed")
for flag in (False,True):
    dump=trial.bind((json.dumps,flag))
    for c in range(128):
        for size in (255,256,257,511,512,513,8193):
            x=chr(c)*size+'\x00'*65
            for value in (x,[x]):
                assert dump(value)==json.dumps(value)
print('3584 dense checks passed')
for cp in range(0,0x110000,257):
    x=chr(cp)*32+'\ud800\n😃'
    assert trial.dumps(x)==json.dumps(x)
print('Unicode sweep passed',len(range(0,0x110000,257)))
