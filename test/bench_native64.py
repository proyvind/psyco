"""Compare the CPython 2.6 interpreter and a Psyco proxy after warm-up."""
from time import time

import struct
import psyco


def xor_loop(n):
    total = 0
    while n:
        total ^= n
        n -= 1
    return total


def main():
    def compilation_marker():
        return __in_psyco__

    assert not compilation_marker() and psyco.proxy(compilation_marker)()
    print "CPython %d-bit, Psyco backend %s" % (8 * struct.calcsize("P"), psyco._psyco.PROCESSOR)
    paths = [xor_loop, psyco.proxy(xor_loop)]
    samples = dict((fn, []) for fn in paths)
    for fn in paths:
        assert fn(1000) == 1000
    for i in range(9):
        for fn in paths[::1 if i % 2 else -1]:
            start = time()
            result = fn(2000000)
            samples[fn].append(time() - start)
            assert result == 2000000
    baseline, compiled = [sorted(samples[fn])[4] for fn in paths]
    print "CPython %.4f s, Psyco %.4f s, %.2fx" % (baseline, compiled, baseline / compiled)
    if hasattr(psyco._psyco, 'native_stats'):
        print "Native blocks compiled and entered:", psyco._psyco.native_stats()


if __name__ == '__main__':
    main()
