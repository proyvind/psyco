"""Paired regression control. Run with the Psyco wheel installed."""
import os
import json
import statistics
import timeit
import pickle
import _pickle
import psyco.pickle

os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
assert pickle.dumps is psyco.pickle.dumps
assert pickle.loads is psyco.pickle.loads
records = [{'id':i, 'price':i / 3.0, 'ok':True} for i in range(24)]
for label, obj in [
    ('records', records),
    ('nested', {"rows": records, "other": [None, (b"abc", 2**80), -0.0]}),
    ('large', [b"x" * 70000, records, list(range(18000))]),
    ('pickle_list', [[list(range(10)), list(range(10))] for _ in range(10)]),
    ('flat512',[i % 256 for i in range(512)]),
    ('mixed',[1]*193+[256]+[1]*63),
    ('late_negative',[1]*193+[-1]+[1]*63),
]:
    for protocol in (5, 2):
        data = _pickle.dumps(obj, protocol)
        assert data == pickle.dumps(obj, protocol)
        assert pickle.loads(data) == obj
        loops = 24 if label == 'large' else 2400
        for op in ('loads', 'dumps'):
            args = (data,) if op == 'loads' else (obj, protocol)
            ts = [timeit.Timer('f(*args)',globals={'f':getattr(m,op),'args':args})
                  for m in (_pickle,pickle)]
            pairs = []
            for i in range(23):
                pair = [0.,0.]
                for j in (i % 2, 1-i%2):
                    pair[j] = ts[j].timeit(loops)/loops
                if i >= 2:
                    pairs.append(pair)
            a,b = map(statistics.median,zip(*pairs))
            print(json.dumps(dict(workload=label,protocol=protocol,op=op,
                 loops=loops,size=len(data),
                 cpython_us=a*1e6,psyco_us=b*1e6,speedup=a/b,
                 wins=sum(x>y for x,y in pairs),pairs_seconds=pairs)),flush=True)
