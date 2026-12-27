import sys
import time

clock = time.perf_counter_ns


def ratio(x, y):
    return x / y


def main():
    before_import = clock()
    import psyco
    before_proxy = clock()
    proxy = psyco.proxy(ratio)
    after_proxy = clock()
    loaded_at_creation = "functools" in sys.modules
    value = proxy(9, 2)
    after_call = clock()
    assert value == 4.5 and proxy.__wrapped__ is ratio
    call_loaded = "functools" in sys.modules

    for _ in range(1000):
        assert psyco.unproxy(psyco.proxy(ratio)) is ratio
    samples = []
    for _ in range(5):
        start = clock()
        for _ in range(3000):
            last = psyco.proxy(ratio)
        samples.append((clock() - start) / 3000)
        assert last.__wrapped__ is ratio and psyco.unproxy(last) is ratio
    import json

    print(json.dumps({
        "import_ns": before_proxy - before_import, "first_proxy_ns": after_proxy - before_proxy,
        "first_result_since_before_import_ns": after_call - before_import,
        "functools_loaded_at_creation": loaded_at_creation, "functools_loaded_after_call": call_loaded,
        "warm_creation_ns": samples, "result": value, "version": sys.version,
    }))


if __name__ == "__main__":
    main()
