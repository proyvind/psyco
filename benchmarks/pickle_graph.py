"""Paired graph codec timings. Run on Linux with msgspec and orjson."""
import json
import os
import platform
import random
import statistics
import timeit
import _pickle
import msgspec
import orjson
import psyco.pickle as fast
import psyco._pickle_fast as native

os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
rng = random.Random(766)
engines = {
    "_pickle": (_pickle.dumps, _pickle.loads),
    "psyco.pickle": (fast.dumps, fast.loads),
    "msgspec.msgpack": (msgspec.msgpack.encode, msgspec.msgpack.decode),
    "orjson": (orjson.dumps, orjson.loads),
    "msgspec.json": (msgspec.json.encode, msgspec.json.decode),
    "json": (json.dumps, json.loads),
    "json.compact": (lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), json.loads),
}
row = {"id": 7, "price": 2.25, "ok": True}
cases = {
    "int_dict": {chr(97+i): i for i in range(16)},
    "record": row,
    "records": [{"id": i, "price": i/3, "ok": True} for i in range(24)],
    "nested": {str(i): dict(row) for i in range(12)},
    "shared_dict": {str(i): row for i in range(12)},
    "shared_list": [row] * 32,
    "mixed_alias": [row, dict(row)] * 16,
    "records_64": [{"id": i, "price": i/3, "ok": True} for i in range(64)],
    "shared_64": [dict(row) for _ in range(8)] * 8,
    "ascii": "abc123" * 4096,
    "unicode": "norsk: æøå 😃" * 1024,
    "escapes": 'a"b\\c\n' * 2048,
}


def measure(name, obj):
    timers = {}
    sizes = {}
    for engine, (encode, decode) in engines.items():
        args = (obj, 5) if engine in ("_pickle", "psyco.pickle") else (obj,)
        data = encode(*args)
        assert decode(data) == obj
        if engine == "psyco.pickle":
            assert data == _pickle.dumps(*args)
        sizes[engine] = len(data.encode("utf-8") if isinstance(data, str) else data)
        for op, f, a in [("dumps", encode, args), ("loads", decode, (data,))]:
            timers[engine, op] = timeit.Timer("f(*a)", globals={"f": f, "a": a})
    order = list(timers)
    for k in order:
        timers[k].timeit(256)
    before = native._graph_stats()
    samples = {k: [] for k in order}
    loops = 2500
    for _ in range(21):
        rng.shuffle(order)
        for k in order:
            samples[k].append(timers[k].timeit(loops) * 1e6 / loops)
    after = native._graph_stats()
    for (engine, op), times in samples.items():
        version = {"msgspec.msgpack": msgspec.__version__, "msgspec.json": msgspec.__version__, "orjson": orjson.__version__}
        print(json.dumps(dict(case=name, engine=engine, op=op,
                              python=platform.python_version(), version=version.get(engine),
                              size=sizes[engine], loops=loops, us=times, median=statistics.median(times),
                              jit_delta=[b-a for a,b in zip(before, after)] if before else None)),
              flush=True)


if __name__ == "__main__":
    for name, obj in cases.items():
        measure(name, obj)
