import psyco, operator, random
rng=random.Random(820)
def num():
    return rng.choice((-1,1))*((1<<rng.choice((15,30,31,32,60,62,63,64,100)))+rng.randrange(-4,5))
a=[num() for _ in range(50000)]
b=[num() for _ in a]
for f,op in [(lambda x,y:x+y,operator.add),(lambda x,y:x-y,operator.sub),(lambda x,y:x*y,operator.mul)]:
    psyco.bind(f)
    try:
        assert list(map(f,a,b))==list(map(op,a,b))
    finally:
        psyco.unbind(f)
print('150000 matched',psyco._psyco.native_stats())
