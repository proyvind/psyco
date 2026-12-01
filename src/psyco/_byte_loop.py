"""Recognize guarded byte reductions in the compiler's normalized operations."""

# Numbering matches the CPython rich comparison constants.
_COMPARE = {"lt": (0, 4), "le": (1, 5), "eq": (2, 2),
            "ne": (3, 3), "gt": (4, 0), "ge": (5, 1)}


def _operand(op, constants, nargs):
    name, index = op
    if name == "load" and index < nargs:
        return index, 0
    if name == "constant" and type(constants[index]) is int:
        return -1, constants[index]
    return None


_BACK = [("poll", 0), ("jump", 4)]


def _guard_end(ops, pos, end):
    """A failed predicate must go directly to the next iteration."""
    if ops[pos] == ("jfalse", end - 2):
        return pos + 1
    if ops[pos] == ("jtrue", pos + 3) and ops[pos + 1:pos + 3] == _BACK:
        return pos + 3
    return None


def _chained_bounds(ops, constants, nargs, term, end):
    # lo <= item < hi keeps a copy of item for the second comparison.
    # Both the failed comparison cleanup and the success jump are verified.
    if ops[7] != term:
        return None
    if ops[8:10] == [("swap", 2), ("copy", 2)]:
        pos = 10
    elif ops[8:11] == [("copy", 1), ("swap", 3), ("swap", 2)]:
        pos = 11
    else:
        return None
    if pos + 4 >= end or ops[pos][0] not in _COMPARE or ops[pos + 3][0] not in _COMPARE:
        return None
    left = _operand(ops[6], constants, nargs)
    right = _operand(ops[pos + 2], constants, nargs)
    success = _guard_end(ops, pos + 4, end)
    if left is None or right is None or success is None:
        return None
    cleanup = success + 1
    if (ops[pos + 1] != ("jfalse", cleanup) or ops[success] != ("jump", cleanup + 3) or
            ops[cleanup:cleanup + 3] != [("drop", 0), *_BACK]):
        return None
    return [(_COMPARE[ops[pos][0]][1], left), (_COMPARE[ops[pos + 3][0]][0], right)], cleanup + 3


def byte_loop(ops, constants, nargs):
    if not (0 < nargs <= 8 and len(ops) >= 14 and type(constants[0]) is int and constants[0] == 0):
        return None
    total, data, item, end = ops[1][1], ops[2][1], ops[5][1], ops[4][1]
    if (data >= nargs or min(total, item) < nargs or total == item or
            ops[:6] != [("constant", 0), ("store", total), ("load", data), ("iter", 0),
                        ("for_next", end), ("store", item)] or
            ops[end:-2] not in ([], [("end_for", 0)], [("end_for", 0), ("drop", 0)]) or
            ops[-2:] != [("load", total), ("ret", 0)]):
        return None
    if ops[end-2:end] != _BACK:
        return None
    term = ("load", item)
    tests, i = _chained_bounds(ops, constants, nargs, term, end) or ([], 6)
    while len(tests) < 2 and i + 4 <= end and ops[i+2][0] in _COMPARE:
        left, right = ops[i:i+2]
        normal, reverse = _COMPARE[ops[i+2][0]]
        if left == term:
            comparison, bound = normal, _operand(right, constants, nargs)
        elif right == term:
            comparison, bound = reverse, _operand(left, constants, nargs)
        else:
            return None
        if bound is None:
            return None
        i = _guard_end(ops, i + 3, end)
        if i is None:
            return None
        tests.append((comparison, bound))

    if ops[i:i+2] != [("load", total), term]:
        return None
    i += 2
    mask, scale = None, (-1, 1)
    if ops[i+1:i+2] == [("bitand", 0)]:
        mask = _operand(ops[i], constants, nargs)
        if mask is None:
            return None
        i += 2
    if ops[i+1:i+2] == [("mul", 0)]:
        scale = _operand(ops[i], constants, nargs)
        i += 2
    if scale is None or i + 4 != end:
        return None
    update = ops[i][0]
    if update not in ("add", "sub") or ops[i+1] != ("store", total):
        return None
    return "byte_loop", data, tuple(tests), mask, scale, (1 if update == "add" else -1)
