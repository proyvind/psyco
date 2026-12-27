"""Common Python 2.7/3 numeric and object workloads."""
from __future__ import division


def average(n, total):
    i = n
    while i > 0:
        total += i
        i -= 1
    return total / n


def scale(x):
    return ((x * 3 + 1) / 7 - 2) / 5


def scale_local(x):
    u = x * 3
    v = u + 1
    w = v / 7
    return (w - 2) / 5


def scale_copied(x):
    a = b = x * 3
    return (a + b - 1) / 7


def scale_overwritten(x):
    a, a = x + 0.25, 2
    return (a + x) / 7 + 0.25


def keyword_sum(a, b, c, d, e, f, g, h, i, j, k, l):
    return a + b * 2 + c * 3 + d + e + f + g + h + i + j + k + l


def ratio(x, y):
    return x / y


def remainder_loop(n, state):
    while n > 0:
        state = (state * 3 - n) % 256
        n -= 1
    return state


def remainder_mixed(x):
    return (x % 8 + 0.25) / 3


def negative_divisor_loop(n, state):
    while n > 0:
        value = state * 3 - n
        state = value // -8 + value % -256
        n -= 1
    return state


def negative_divisor_mixed(x):
    return (x // -8 + x % -256 + 0.25) / 3


def square_int(x):
    return x ** 2


def square_mixed(x):
    return (x ** 2 + 0.25) / 3


def square_bytes(data):
    total = 0
    for item in data:
        total += item ** 2
    return total


def bitmix(n, state):
    while n > 0:
        state = ((state << 5) ^ (state >> 3) ^ n) & 0xfffffff
        n -= 1
    return state


def float_loop(n, x):
    while n > 0:
        x = (x * 0.9999 + 0.125) / 1.0001
        n -= 1
    return x


def fibonacci(n):
    if n < 2:
        return n
    return fibonacci(n - 1) + fibonacci(n - 2)


class Point(object):
    __slots__ = ('x', 'y')

    def __init__(self, x, y):
        self.x = x
        self.y = y

    def area(self):
        return self.x * self.y


def objects(n):
    total = 0
    for i in range(n):
        point = Point(i, i + 1)
        total += point.area()
    return total


def collections(n):
    items = [i * i % 97 for i in range(n)]
    counts = {}
    for x in items:
        counts[x] = counts.get(x, 0) + 1
    return sum(k * v for k, v in counts.items())


def text_scan(n):
    text = 'Python compilation and runtime benchmarking. ' * n
    return text.count('n') + len(text.split())
