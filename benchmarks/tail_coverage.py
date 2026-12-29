"""Build with CFLAGS=-DPSYCO_TEST_TAIL_GUARD. Run separately from timings."""
import json
import sys

import psyco
from tail_guard import kernel


def measure(mode):
    if mode == 'proxy':
        fn = psyco.proxy(kernel)
    elif mode == 'bind':
        psyco.bind(kernel)
        fn = kernel
    else:
        raise ValueError(mode)
    backend = psyco._psyco
    rows = []
    for name, a, b, c in [('mixed', 2**53+1, -2**53, .5),
                          ('small', 3, -2, 2), ('wide', 2**53+1, -2**53, 2),
                          ('mixed_again', 2**53+1, -2**53, .5)]:
        for n in (30000, 300000):
            total = 0
            start = backend._tail_hits()
            entered = backend.native_stats()[1]
            for _ in range(n):
                total += fn(a, b, c)
            hits = backend._tail_hits() - start
            completed = backend.native_stats()[1] - entered
            if total != n * c:
                raise ValueError(name)
            rows.append(dict(case=name, calls=n, hits=hits, completed=completed))
    return rows


if __name__ == '__main__':
    print(json.dumps(measure(sys.argv[1])))
