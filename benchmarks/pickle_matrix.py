"""Run under each interpreter: python pickle_matrix.py [psyco|stock|formats|cinder].
One JSON line per codec/workload, measured in seconds per operation.
Works on Python 2.7 for the protocol 2 comparison.
"""
from __future__ import division, print_function
import sys
import timeit
import json
import pickle
import platform
import time
import gc

mode = sys.argv[1] if len(sys.argv) > 1 else 'stock'
if sys.platform.startswith('java'):
    from java.lang import System
    clock = lambda: System.nanoTime()/1e9
else:
    clock = getattr(time, 'perf_counter', time.time)
cases = [
    ('pickle_list', [[list(range(10)), list(range(10))] for _ in range(10)]),
    ('flat512', [i % 256 for i in range(512)]),
    ('records', [{'id':i, 'price':i/3.0, 'ok':True} for i in range(24)]),
    ('mixed', [1]*193+[256]+[1]*63),
]
if mode == 'cinder':
    import cinderx
    import cinderx.jit
    assert cinderx.is_initialized() and cinderx.jit.is_enabled()
    cinderx.jit.auto()

# Longer mode for tiered runtimes. Keep the short screen as the default.
warmed = '--warmed' in sys.argv[2:]


def picklers(proto):
    if mode == 'psyco':
        import _pickle
        import psyco.pickle as fast
        assert fast.dumps is pickle.dumps
        return [('_pickle', _pickle.dumps, _pickle.loads),
                ('psyco.pickle', fast.dumps, fast.loads)]
    if mode == 'pure':
        return [('pure Python', pickle._dumps, pickle._loads)]
    if mode == 'third':
        import cloudpickle, dill
        return [('cloudpickle '+cloudpickle.__version__, cloudpickle.dumps, cloudpickle.loads),
                ('dill '+dill.__version__, dill.dumps, dill.loads)]
    if mode == 'formats':
        import msgpack, msgspec, orjson, marshal
        return [('MessagePack '+msgpack.__version__, msgpack.packb, msgpack.unpackb),
                ('msgspec '+msgspec.__version__, msgspec.msgpack.encode, msgspec.msgpack.decode),
                ('orjson '+orjson.__version__, orjson.dumps, orjson.loads),
                ('msgspec.json '+msgspec.__version__, msgspec.json.encode, msgspec.json.decode),
                ('json', json.dumps, json.loads),
                ('json.compact UTF8', lambda x: json.dumps(x, ensure_ascii=False, separators=(',', ':')).encode('utf-8'), json.loads),
                ('marshal', marshal.dumps, marshal.loads)]
    if mode == 'array':
        import numpy as np
        import pyarrow as pa
        import io
        def np_save(x):
            f=io.BytesIO()
            np.save(f, x, allow_pickle=False)
            return f.getvalue()
        def np_load(b):
            return np.load(io.BytesIO(b), allow_pickle=False).tolist()
        def arrow_save(x):
            table=pa.table({'x':x})
            stream=pa.BufferOutputStream()
            with pa.ipc.new_stream(stream, table.schema) as writer:
                writer.write_table(table)
            return stream.getvalue()
        def arrow_load(b):
            return pa.ipc.open_stream(b).read_all().column(0).to_pylist()
        return [('NumPy '+np.__version__, np_save,np_load),
                ('Arrow '+pa.__version__,arrow_save,arrow_load)]
    if sys.version_info[0] == 2:
        import cPickle
        return [('cPickle', cPickle.dumps,cPickle.loads),
                ('pickle', pickle.dumps,pickle.loads)]
    return [('pickle', pickle.dumps,pickle.loads)]

def median(samples):
    return sorted(samples)[len(samples)//2]

def run(protocol, workload, obj):
    bench = []
    for name, dump, load in picklers(protocol):
        params = (obj,) if protocol is None else (obj,protocol)
        b = dump(*params)
        assert load(b) == obj
        if mode == 'psyco':
            import _pickle
            assert b == _pickle.dumps(*params)
            assert _pickle.loads(b) == obj
        row = dict(engine=name, version=sys.version, workload=workload,
                   protocol=protocol, size=len(b.encode('utf-8') if isinstance(b, type(u'')) else b), gc=gc.isenabled(),
                   dumps=[], loads=[])
        for key, func, arg in [('dumps', dump, params),('loads', load, (b,))]:
            def batch(count, f=func, args=arg):
                it = range(count)
                t = clock()
                for _ in it:
                    f(*args)
                return (clock()-t)/count
            first=batch(8)
            count=max(4,min(5000,int(0.003/max(first,1e-9))))
            if warmed:
                count = 16 if name == 'pickle' and sys.version_info[0] == 2 else 128
            row['warmup_batches'] = 24 if warmed else 4
            for _ in range(row['warmup_batches']):
                batch(count)
            row[key+'_loops']=count
            bench.append((row,key,batch,count))
    for i in range(21 if warmed else (15 if mode == 'psyco' else 7)):
        for row,key,batch,count in (bench if i%2==0 else reversed(bench)):
            row[key].append(batch(count))
    for row,_,_,_ in bench[::2]:
        for key in ('dumps','loads'):
            row[key+'_us']=median(row[key])*1e6
        print(json.dumps(row))
        sys.stdout.flush()

for proto in ([None] if mode in ('formats','array') else
              [2] if pickle.HIGHEST_PROTOCOL < 5 else [5,2]):
    for label, value in (cases[:1] if warmed else cases):
        if mode == 'array' and label=='records':
            continue
        run(proto,label,value)
