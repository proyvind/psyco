"""Lower side-effect-free field reads and simple state updates for the 3.15 frame backend."""

from opcode import _inline_cache_entries, opmap

from ._support import _UNSUPPORTED_CODE_FLAGS

# Canonical 3.15 wordcode has one cache unit after RESUME. Code objects
# without names cannot have an object plan; a container or arbitrary call
# in them also rules out the numeric frontend.
_IMPOSSIBLE_NUMERIC = bytes(opmap[name] for name in (
    "BUILD_LIST", "BUILD_TUPLE", "BUILD_MAP", "BUILD_SET", "BUILD_SLICE",
    "BINARY_SLICE", "UNPACK_SEQUENCE", "CALL", "MAKE_FUNCTION", "FORMAT_SIMPLE",
))
_NUMERIC_NAMES = frozenset(("__in_psyco__", "bit_count", "bit_length"))
_FAST = (opmap["LOAD_FAST"], opmap["LOAD_FAST_BORROW"])
# The initial LOAD_ATTR in this prefix begins at byte 6.
_AFTER_ATTR = 6 + 2 * (1 + _inline_cache_entries["LOAD_ATTR"])
_READ_TAILS = frozenset(opmap[name] for name in (
    "RETURN_VALUE", "COPY", "TO_BOOL", "NOT_TAKEN", "RESUME", "EXTENDED_ARG",
))

# Each term reads a field of the first argument. Branches may only exit at RETURN_VALUE.
_NEGATE = 1
_RETURN_TRUE = 2
_RETURN_FALSE = 4


def _waiting(obj):
    return obj.first or (not obj.second and obj.third)


def _runnable(obj):
    return obj.first and obj.second and not obj.third


def _guarded_index(obj, index):
    item = _work_area.items[index]
    if item is None:
        raise Exception("Missing item %d" % index)
    return item


def _write_three(obj):
    obj.first = True
    obj.second = False
    obj.third = None
    return obj


# Full bytecode matches preserve the operand indices, caches and exit targets.
_TRIPLE_FLAGS = {
    _waiting.__code__.co_code: (_RETURN_TRUE, _NEGATE | _RETURN_FALSE, 0),
    _runnable.__code__.co_code: (_RETURN_FALSE, _RETURN_FALSE, _NEGATE),
}
_GUARDED_INDEX_CODE = _guarded_index.__code__.co_code
# Compare the canonical stores and return in full, allowing only the
# Supported constant loads to vary for two-field plans.
_WRITE_THREE = _write_three.__code__.co_code
_STORE_UNIT = 2 * (3 + _inline_cache_entries["STORE_ATTR"])
_WRITE_1_END = 4 + _STORE_UNIT
_WRITE_2_END = 4 + 2 * _STORE_UNIT
_WRITE_2, _WRITE_3 = 5 + _STORE_UNIT, 5 + 2 * _STORE_UNIT
_WRITE_END = 4 + 3 * _STORE_UNIT
_WRITE_RETURNS = {_WRITE_THREE[_WRITE_END:]: True,
                  (lambda: None).__code__.co_code[4:]: False}
_WRITE_VALUES = {_WRITE_THREE[5]: True, _WRITE_THREE[_WRITE_2]: False,
                 _WRITE_THREE[_WRITE_3]: None}
_NO_WRITE = object()
_WRITE_INT_OPS = (opmap["LOAD_SMALL_INT"], opmap["LOAD_CONST"])


def _one_write(body, name):
    if (body[:5] != _WRITE_THREE[:5] or body[5] not in _WRITE_VALUES
            or body[6:_WRITE_1_END] != _WRITE_THREE[6:_WRITE_1_END]):
        return None
    return_self = _WRITE_RETURNS.get(body[_WRITE_1_END:])
    if return_self is None:
        return None
    return "write_fields", ((name, _WRITE_VALUES[body[5]]),), return_self


def _write_value(op, arg, consts):
    if op == opmap["LOAD_COMMON_CONSTANT"]:
        return _WRITE_VALUES.get(arg, _NO_WRITE)
    if op == opmap["LOAD_SMALL_INT"]:
        return arg
    if op == opmap["LOAD_CONST"] and arg < len(consts) and type(consts[arg]) is int:
        return consts[arg]
    return _NO_WRITE


def _two_writes(body, names, consts):
    if (body[:4] != _WRITE_THREE[:4]
            or body[6:_WRITE_2 - 1] != _WRITE_THREE[6:_WRITE_2 - 1]
            or body[_WRITE_2 + 1:_WRITE_2_END] != _WRITE_THREE[_WRITE_2 + 1:_WRITE_2_END]):
        return None
    return_self = _WRITE_RETURNS.get(body[_WRITE_2_END:])
    if return_self is None:
        return None
    a = _write_value(body[4], body[5], consts)
    b = _write_value(body[_WRITE_2 - 1], body[_WRITE_2], consts)
    if a is not _NO_WRITE and b is not _NO_WRITE:
        return "write_fields", ((names[0], a), (names[1], b)), return_self
    return None


def _three_writes(body, names):
    if (len(body) != len(_WRITE_THREE) or body[:5] != _WRITE_THREE[:5]
            or body[6:_WRITE_2] != _WRITE_THREE[6:_WRITE_2]
            or body[_WRITE_2 + 1:_WRITE_3] != _WRITE_THREE[_WRITE_2 + 1:_WRITE_3]
            or body[_WRITE_3 + 1:_WRITE_END] != _WRITE_THREE[_WRITE_3 + 1:_WRITE_END]):
        return None
    return_self = _WRITE_RETURNS.get(body[_WRITE_END:])
    if return_self is None:
        return None
    a, b, c = body[5], body[_WRITE_2], body[_WRITE_3]
    if a in _WRITE_VALUES and b in _WRITE_VALUES and c in _WRITE_VALUES:
        return "write_fields", ((names[0], _WRITE_VALUES[a]), (names[1], _WRITE_VALUES[b]),
                                (names[2], _WRITE_VALUES[c])), return_self
    return None


def _receiver(op):
    return op.opname in ("LOAD_FAST", "LOAD_FAST_BORROW") and op.arg == 0


def _reads(ops):
    fields = []
    i = 0
    while i + 2 < len(ops):
        if not _receiver(ops[i]) or ops[i + 1].opname != "LOAD_ATTR" or ops[i + 1].arg & 1:
            return None
        name = ops[i + 1].argval
        i += 2
        flags = 0
        if [x.opname for x in ops[i:i + 2]] == ["TO_BOOL", "UNARY_NOT"]:
            flags = _NEGATE
            i += 2
        if i == len(ops) - 1:
            fields.append((name, flags))
            return "read_fields", tuple(fields), None
        branch = ops[i:i + 4]
        if len(branch) != 4 or (branch[0].opname, branch[0].arg) != ("COPY", 1):
            return None
        if branch[1].opname != "TO_BOOL" or branch[3].opname != "POP_TOP":
            return None
        jump = branch[2]
        if jump.argval != ops[-1].offset or jump.opname not in ("POP_JUMP_IF_TRUE", "POP_JUMP_IF_FALSE"):
            return None
        flags |= _RETURN_TRUE if jump.opname == "POP_JUMP_IF_TRUE" else _RETURN_FALSE
        fields.append((name, flags))
        i += 4
    return None


def _writes(ops):
    if (len(ops) - 2) % 3:
        return None
    fields = []
    for i in range(0, len(ops) - 2, 3):
        value, receiver, store = ops[i:i + 3]
        if (value.opname != "LOAD_COMMON_CONSTANT" or
                type(value.argval) not in (bool, type(None)) or
                not _receiver(receiver) or store.opname != "STORE_ATTR"):
            return None
        fields.append((store.argval, value.argval))
    ret = ops[-2]
    if _receiver(ret):
        return "write_fields", tuple(fields), True
    if ret.opname == "LOAD_COMMON_CONSTANT" and ret.argval is None:
        return "write_fields", tuple(fields), False
    return None


def _indexed(ops, nargs):
    # Compile the successful path of global.field[arg]. An optional None
    # branch can contain arbitrary Python: its first instruction is never
    # reached by native code and a miss replays from the original frame.
    if len(ops) < 5:
        return None
    glob, field, index, subscript = ops[:4]
    if (glob.arg & 1 or field.opname != "LOAD_ATTR" or field.arg & 1 or
            index.opname not in ("LOAD_FAST", "LOAD_FAST_BORROW") or index.arg >= nargs or
            subscript.opname != "BINARY_OP" or subscript.argrepr != "[]"):
        return None
    guard_none = len(ops) != 5
    if guard_none:
        if len(ops) < 9:
            return None
        store, load, branch = ops[4:7]
        returned = ops[-2]
        if (store.opname != "STORE_FAST" or store.arg < nargs or
                load.opname not in ("LOAD_FAST", "LOAD_FAST_BORROW") or load.arg != store.arg or
                branch.opname != "POP_JUMP_IF_NOT_NONE" or branch.argval != returned.offset or
                returned.opname not in ("LOAD_FAST", "LOAD_FAST_BORROW") or returned.arg != store.arg):
            return None
    return "index_field", ((field.argval, 0),), (glob.argval, index.arg, guard_none)


# Match the running interpreter's complete wordcode, including cache slots.
# No constants or names are read. Return fresh lists just like compiler.lower.
_BINARY_PLANS = {
    (lambda a, b: a + b).__code__.co_code: ("add", "fadd"),
    (lambda a, b: a - b).__code__.co_code: ("sub", "fsub"),
    (lambda a, b: a * b).__code__.co_code: ("mul", "fmul"),
    (lambda a, b: a / b).__code__.co_code: (None, "fdiv"),
    (lambda a, b: a & b).__code__.co_code: ("bitand", None),
    (lambda a, b: a | b).__code__.co_code: ("bitor", None),
    (lambda a, b: a ^ b).__code__.co_code: ("bitxor", None),
    (lambda a, b: a << b).__code__.co_code: ("lshift", None),
    (lambda a, b: a >> b).__code__.co_code: ("rshift", None),
}


# Keep both operations separate. In particular, do not contract the product
# and sum or convert an integer intermediate before true division.
_COMPOUND_PLANS = {
    (lambda a, b, c: a * b + c).__code__.co_code: (("mul", "add"), ("fmul", "fadd")),
    (lambda a, b, c: a * b - c).__code__.co_code: (("mul", "sub"), ("fmul", "fsub")),
    (lambda a, b, c: (a + b) / c).__code__.co_code: (None, ("fadd", "fdiv")),
    (lambda a, b, c: (a - b) / c).__code__.co_code: (None, ("fsub", "fdiv")),
    (lambda a, b, c: a * b / c).__code__.co_code: (None, ("fmul", "fdiv")),
}


def _compound_plan(ops):
    if ops is None:
        return None
    first, second = ops
    return [("load", 0), ("load", 1), (first, 0), ("load", 2), (second, 0), ("ret", 0)], ()


def _binary_plan(op):
    if op is None:
        return None
    return [("load", 0), ("load", 1), (op, 0), ("ret", 0)], ()


def lower_frame(code):
    names = code.co_names
    body = code.co_code
    if not names:
        if (code.co_argcount in (2, 3) and code.co_nlocals == code.co_argcount
                and code.co_stacksize == 2
                and not code.co_kwonlyargcount and not code.co_cellvars and not code.co_freevars
                and code.co_flags & 1 and not code.co_flags & _UNSUPPORTED_CODE_FLAGS
                and not code.co_exceptiontable):
            if code.co_argcount == 2:
                pair = _BINARY_PLANS.get(body)
                if pair is not None:
                    return _binary_plan(pair[0]), _binary_plan(pair[1])
            else:
                pair = _COMPOUND_PLANS.get(body)
                if pair is not None:
                    return _compound_plan(pair[0]), _compound_plan(pair[1])
        opcodes = body[::2]
        if len(opcodes.translate(None, _IMPOSSIBLE_NUMERIC)) < len(opcodes):
            return None
        from .compiler import lower
        return lower(code)
    numeric = _NUMERIC_NAMES.issuperset(names) or "__in_psyco__" in names
    if not numeric:
        if (len(body) < 8 or len(body) > 512 or not code.co_argcount or code.co_cellvars
                or code.co_freevars or code.co_flags & (0x04 | 0x08)):
            return None
        first, arg = body[4], body[5]
        if first in _FAST and body[6] == opmap["LOAD_ATTR"]:
            if body[7] & 1:
                return "method_prefix"
            if arg or len(body) <= _AFTER_ATTR or body[_AFTER_ATTR] not in _READ_TAILS:
                return None
            if (body[0] == opmap["RESUME"] and body[1] == 0 and code.co_flags & 1
                    and not code.co_exceptiontable and len(body) == _AFTER_ATTR + 2
                    and body[_AFTER_ATTR] == opmap["RETURN_VALUE"] and body[7] >> 1 < len(names)):
                return "read_fields", ((names[body[7] >> 1], 0),), None
        elif first in _WRITE_INT_OPS:
            if (len(names) == 2 and code.co_flags & 1
                    and not (code.co_flags & _UNSUPPORTED_CODE_FLAGS or code.co_exceptiontable)):
                return _two_writes(body, names, code.co_consts)
            return None
        elif first not in (opmap["LOAD_COMMON_CONSTANT"], opmap["LOAD_GLOBAL"], opmap["EXTENDED_ARG"], opmap["NOP"], opmap["NOT_TAKEN"]):
            return None
        if (len(names) <= 3 and code.co_flags & 1
                and not (code.co_flags & _UNSUPPORTED_CODE_FLAGS or code.co_exceptiontable)):
            if first == opmap["LOAD_COMMON_CONSTANT"]:
                if len(names) == 1:
                    write_plan = _one_write(body, names[0])
                elif len(names) == 2:
                    write_plan = _two_writes(body, names, code.co_consts)
                else:
                    write_plan = _three_writes(body, names)
                if write_plan is not None:
                    return write_plan
            if len(names) == 3:
                flags = _TRIPLE_FLAGS.get(body)
                if flags is not None:
                    return "read_fields", tuple(zip(names, flags)), None
                # A None result replays the original frame, including its error branch.
                if (body == _GUARDED_INDEX_CODE
                        and code.co_argcount + code.co_kwonlyargcount >= 2):
                    return "index_field", ((names[1], 0),), (names[0], 1, True)
    import dis
    from .compiler import _REJECT, lower
    plan = lower(code) if numeric else None
    if plan is not None or not code.co_names:
        return plan
    if (code.co_argcount < 1 or code.co_flags & _REJECT or not code.co_flags & 1 or
            code.co_cellvars or code.co_freevars or code.co_exceptiontable or len(code.co_code) > 512):
        return None
    ops = [op for op in dis.get_instructions(code) if op.opname not in ("RESUME", "NOT_TAKEN")]
    if (len(ops) >= 3 and ops[0].opname in ("LOAD_FAST", "LOAD_FAST_BORROW") and
            ops[1].opname == "LOAD_ATTR" and ops[1].arg & 1):
        return "method_prefix"
    if len(ops) < 3 or ops[-1].opname != "RETURN_VALUE":
        return None
    if ops[0].opname == "LOAD_GLOBAL":
        return _indexed(ops, code.co_argcount + code.co_kwonlyargcount)
    return _reads(ops) if _receiver(ops[0]) else _writes(ops)
