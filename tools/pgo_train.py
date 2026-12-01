"""Exercise the numeric, field and object evaluators while building with GCC PGO.

The training inputs are independent of benchmarks/compare_cinderx.py.
Run with the instrumented extension on sys.path.
"""

import psyco


class Node:
    def __init__(self, key, weight):
        self.key = key
        self.weight = weight
        self.left = None
        self.right = None

    def empty(self):
        return self.left is None and self.right is None

    def accumulate(self, value):
        self.weight += value
        return self.weight

    def evaluate(self, value):
        if self.left is not None:
            value = self.left.evaluate(value)
        if self.right is not None:
            value = self.right.evaluate(value)
        return self.accumulate(value & 7)


class Difference(Node):
    def accumulate(self, value):
        self.weight -= value
        return self.weight


class Exclusive(Node):
    def accumulate(self, value):
        self.weight = self.weight ^ value
        return self.weight


def insert(root, node):
    while root is not None:
        if node.key < root.key:
            if root.left is None:
                root.left = node
                return
            root = root.left
        else:
            if root.right is None:
                root.right = node
                return
            root = root.right


class Visitor:
    def __init__(self):
        self.active = True
        self.skipped = False
        self.matched = False
        self.count = 0

    def enabled(self):
        return self.active and not self.skipped

    def mark(self):
        self.matched = True
        return self

    def find(self, root, key):
        while root is not None:
            if root.key == key:
                self.count += 1
                self.mark()
                return root
            if key < root.key:
                root = root.left
            else:
                root = root.right
        return None


class Registers:
    def __init__(self):
        self.value = 1
        self.count = 0
        self.active = False
        self.paused = False

    def start(self):
        self.active = True
        self.paused = False
        return self

    def available(self):
        return self.active and not self.paused


class Instruction:
    def __init__(self, operand, successor):
        self.operand = operand
        self.successor = successor

    def next(self):
        return self.successor


class Add(Instruction):
    def execute(self, registers):
        registers.value += self.operand
        return self.next()


class Mask(Instruction):
    def execute(self, registers):
        registers.value = registers.value & self.operand
        return self.next()


class Flip(Instruction):
    def execute(self, registers):
        registers.value = registers.value ^ self.operand
        return self.next()


def interpret(entry, registers):
    registers.start()
    op = entry
    while op is not None:
        if registers.available():
            op = op.execute(registers)
            registers.count += 1
        else:
            break
    return registers.value


def advance(value):
    return value * 13 + value - 5


def fold(seq):
    total = 0
    for item in seq:
        total += item
    return total


def count_bits(seq):
    total = 0
    for item in seq:
        total += item.bit_count()
    return total


def xor_items(seq):
    result = 0
    for item in seq:
        result ^= item
    return result


def square_sum(seq):
    total = 0
    for item in seq:
        total += item * item
    return total


def train_reductions():
    add, bits, xor = psyco.proxy(fold), psyco.proxy(count_bits), psyco.proxy(xor_items)
    squares = psyco.proxy(square_sum)
    for n in (9, 30, 81, 207, 469, 790, 3201, 8192):
        data = bytes((37 * i + 3) & 255 for i in range(n))
        numbers = tuple(data)
        expected = sum(data)
        population = sum(item.bit_count() for item in data)
        view = memoryview(data)[1:]
        parity = xor_items(view)
        squared = square_sum(data)
        for _ in range(80):
            assert add(data) == expected and add(numbers) == expected
            assert bits(data) == population and xor(view) == parity
            assert squares(data) == squared


def segment(n):
    total = 0
    while n > 0:
        total ^= n
        n -= 1
    return total


def train():
    root = Node(0, 1)
    kinds = Node, Difference, Exclusive
    for i in range(1, 127):
        insert(root, kinds[i % 3]((53 * i) % 127, i))
    visitor = Visitor()
    for i in range(1800):
        node = visitor.find(root, (i * 11) % 127)
        assert node is not None and visitor.enabled()
        root.evaluate(i & 31)
        if node.empty():
            node.accumulate(i & 15)
        advance(i)
        advance(i * 0.25)
        fold((1, 3, 11, 9))
        segment(24)
    assert visitor.count == 1800

    registers = Registers()
    entry = None
    for i in range(72):
        entry = (Add, Flip, Mask)[i % 3](i + 31, entry)
    for _ in range(3500):
        interpret(entry, registers)
    assert registers.count == 72 * 3500


if __name__ == "__main__":
    assert hasattr(psyco._psyco, "_set_compiler")
    psyco.full()
    train()
