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


def _guard_end(ops, pos, end, negated=False):
    """Recognize either layout of a guard that skips the update."""
    skip, enter = ("jtrue", "jfalse") if negated else ("jfalse", "jtrue")
    if ops[pos] == (skip, end - 2):
        return pos + 1
    if ops[pos] == (enter, pos + 3) and ops[pos + 1:pos + 3] == _BACK:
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


def _item(ops, i, term, constants, nargs):
    """Read a byte, optionally masked, and return its mask and successor."""
    if ops[i] != term:
        return None
    if ops[i + 2:i + 3] == [("bitand", 0)]:
        mask = _operand(ops[i + 1], constants, nargs)
        return None if mask is None else (mask, i + 3)
    return None, i + 1


def _predicate(ops, i, end, term, constants, nargs):
    item = _item(ops, i, term, constants, nargs)
    if item is None:
        bound = _operand(ops[i], constants, nargs)
        item = _item(ops, i + 1, term, constants, nargs)
        if bound is None or item is None:
            return None
        mask, pos = item
        if ops[pos][0] not in _COMPARE:
            return None
        comparison = _COMPARE[ops[pos][0]][1]
        pos += 1
    else:
        mask, pos = item
        if ops[pos + 1][0] in _COMPARE:
            bound = _operand(ops[pos], constants, nargs)
            if bound is None:
                return None
            comparison = _COMPARE[ops[pos + 1][0]][0]
            pos += 2
        else:
            comparison, bound = 3, (-1, 0)  # Truth of the byte expression.
    after = _guard_end(ops, pos, end)
    if after is None:
        # An explicit continue or a negated predicate takes the opposite edge.
        after = _guard_end(ops, pos, end, negated=True)
        if after is None:
            return None
        comparison = (5, 4, 3, 2, 1, 0)[comparison]
    test = (comparison, bound) if mask is None else (comparison, bound, mask)
    return test, after


def _accumulator(ops, i, end, total, term, constants, nargs):
    if i + 3 == end and ops[i][0] in ("inc_local", "dec_local") and ops[i][1] == total:
        return "byte_count", None, (-1, 1), 1 if ops[i][0] == "inc_local" else -1
    if ops[i] != ("load", total):
        return None
    i += 1
    item = _item(ops, i, term, constants, nargs)
    mask = None
    if item is None:
        kind = "byte_count"
        scale = _operand(ops[i], constants, nargs)
        i += 1
    else:
        kind = "byte_loop"
        mask, i = item
        scale = (-1, 1)
        if ops[i + 1:i + 2] == [("mul", 0)]:
            scale = _operand(ops[i], constants, nargs)
            i += 2
    if scale is None or i + 4 != end or ops[i + 1] != ("store", total):
        return None
    update = ops[i][0]
    if update not in ("add", "sub"):
        return None
    return kind, mask, scale, 1 if update == "add" else -1


def byte_loop(ops, constants, nargs):
    if not (0 < nargs <= 8 and len(ops) >= 11 and type(constants[0]) is int and constants[0] == 0):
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
    while len(tests) < 2 and i + 3 < end:
        predicate = _predicate(ops, i, end, term, constants, nargs)
        if predicate is None:
            break
        test, i = predicate
        tests.append(test)
    update = _accumulator(ops, i, end, total, term, constants, nargs)
    if update is None:
        return None
    kind, mask, scale, direction = update
    return kind, data, tuple(tests), mask, scale, direction
