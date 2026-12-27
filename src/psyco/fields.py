"""Lower side-effect-free field reads and simple state updates for the 3.15 frame backend."""

from opcode import _common_constants, _inline_cache_entries, opmap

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


def _both(obj):
    return obj.first and obj.second


def _either(obj):
    return obj.first or obj.second


def _waiting(obj):
    return obj.first or (not obj.second and obj.third)


def _runnable(obj):
    return obj.first and obj.second and not obj.third


# Match the complete canonical stream so operand indices, jump destinations
# and inline caches follow the CPython minor used to build these templates.
_PAIR_EXITS = {
    _both.__code__.co_code: _RETURN_FALSE,
    _either.__code__.co_code: _RETURN_TRUE,
}
_TRIPLE_FLAGS = {
    _waiting.__code__.co_code: (_RETURN_TRUE, _NEGATE | _RETURN_FALSE, 0),
    _runnable.__code__.co_code: (_RETURN_FALSE, _RETURN_FALSE, _NEGATE),
}

_LOAD_COMMON = opmap["LOAD_COMMON_CONSTANT"]
_WRITE_CONSTANTS = {index: value for index, value in enumerate(_common_constants)
                    if value is None or type(value) is bool}
_NONE_INDEX = next(index for index, value in _WRITE_CONSTANTS.items() if value is None)
_RETURN = bytes((opmap["RETURN_VALUE"], 0))
_RETURN_NONE = bytes((_LOAD_COMMON, _NONE_INDEX)) + _RETURN
_RETURN_SELF = tuple(bytes((load, 0)) + _RETURN for load in _FAST)
_RESUME = bytes((opmap["RESUME"], 0)) + bytes(2 * _inline_cache_entries["RESUME"])
_STORE_ATTR = opmap["STORE_ATTR"]
_STORE_CACHE = bytes(2 * _inline_cache_entries["STORE_ATTR"])
_STORE_SIZE = 6 + len(_STORE_CACHE)


def _constant_writes(body, names):
    """Decode canonical constant stores to the first argument in bytecode order."""
    count, tail = divmod(len(body) - len(_RESUME) - len(_RETURN_NONE), _STORE_SIZE)
    if tail or not 1 <= count <= 8 or not body.startswith(_RESUME):
        return None
    end = body[-4:]
    return_self = end in _RETURN_SELF
    if not return_self and end != _RETURN_NONE:
        return None
    fields = []
    for offset in range(len(_RESUME), len(body) - 4, _STORE_SIZE):
        load, constant, receiver, arg, store, name = body[offset:offset + 6]
        if (load != _LOAD_COMMON or constant not in _WRITE_CONSTANTS or receiver not in _FAST
                or arg or store != _STORE_ATTR or name >= len(names)
                or body[offset + 6:offset + _STORE_SIZE] != _STORE_CACHE):
            return None
        fields.append((names[name], _WRITE_CONSTANTS[constant]))
    return "write_fields", tuple(fields), return_self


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


def _slot_selection(code, ops):
    from .compiler import _slot_selection_code

    compares = tuple(op.argval for op in ops if op.opname == "COMPARE_OP")
    if not 1 <= len(compares) == len(code.co_names) <= 8:
        return None
    if any(op not in ("<", "<=", ">", ">=") for op in compares):
        return None
    ret = ops[-2]
    return_self = _receiver(ret)
    if not return_self and (ret.opname != "LOAD_COMMON_CONSTANT" or ret.argval is not None):
        return None
    if code.co_code != _slot_selection_code(compares, return_self):
        return None
    return "select_slots", tuple(zip(code.co_names, compares)), return_self


def _argument_writes(ops, nargs):
    # In 3.15 two borrowed loads occupy a single word.
    if not 4 <= len(ops) <= 18 or len(ops) % 2:
        return None
    fields = []
    for load, store in zip(ops[:-2:2], ops[1:-2:2]):
        if (load.opname != "LOAD_FAST_BORROW_LOAD_FAST_BORROW" or load.arg & 15
                or load.arg >> 4 >= nargs or store.opname != "STORE_ATTR"):
            return None
        fields.append((store.argval, load.arg >> 4))
    if len({name for name, _ in fields}) != len(fields):
        return None
    ret = ops[-2]
    if _receiver(ret):
        return "write_arguments", tuple(fields), True
    if ret.opname == "LOAD_COMMON_CONSTANT" and ret.argval is None:
        return "write_arguments", tuple(fields), False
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


def lower_frame(code):
    names = code.co_names
    body = code.co_code
    if not names:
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
            if arg or len(body) <= _AFTER_ATTR:
                return None
            if body[_AFTER_ATTR] not in _READ_TAILS:
                if (code.co_argcount < 2 or len(body) <= _AFTER_ATTR + 2
                        or body[_AFTER_ATTR] not in _FAST or body[_AFTER_ATTR + 1] != 1
                        or body[_AFTER_ATTR + 2] != opmap["LOAD_ATTR"]):
                    return None
            if (body[0] == opmap["RESUME"] and body[1] == 0 and code.co_flags & 1
                    and not code.co_exceptiontable and len(body) == _AFTER_ATTR + 2
                    and body[_AFTER_ATTR] == opmap["RETURN_VALUE"] and body[7] >> 1 < len(names)):
                return "read_fields", ((names[body[7] >> 1], 0),), None
        elif first == opmap["LOAD_FAST_BORROW_LOAD_FAST_BORROW"]:
            if arg & 15 or body[6] != opmap["STORE_ATTR"]:
                return None
        elif first not in (opmap["LOAD_COMMON_CONSTANT"], opmap["LOAD_GLOBAL"], opmap["EXTENDED_ARG"], opmap["NOP"], opmap["NOT_TAKEN"]):
            return None
    if numeric:
        from .compiler import lower
        plan = lower(code)
        if plan is not None:
            return plan
    if (code.co_argcount < 1 or code.co_flags & _UNSUPPORTED_CODE_FLAGS or not code.co_flags & 1 or
            code.co_cellvars or code.co_freevars or code.co_exceptiontable or len(body) > 512):
        return None
    if len(names) == 2:
        exit_flag = _PAIR_EXITS.get(body)
        if exit_flag is not None:
            return "read_fields", ((names[0], exit_flag), (names[1], 0)), None
    elif len(names) == 3:
        flags = _TRIPLE_FLAGS.get(body)
        if flags is not None:
            return "read_fields", tuple(zip(names, flags)), None
    if len(body) > 4 and body[4] == _LOAD_COMMON:
        plan = _constant_writes(body, names)
        if plan is not None:
            return plan
    import dis
    ops = [op for op in dis.get_instructions(code) if op.opname not in ("RESUME", "NOT_TAKEN")]
    if (len(ops) >= 3 and ops[0].opname in ("LOAD_FAST", "LOAD_FAST_BORROW") and
            ops[1].opname == "LOAD_ATTR" and ops[1].arg & 1):
        return "method_prefix"
    if len(ops) < 3 or ops[-1].opname != "RETURN_VALUE":
        return None
    if ops[0].opname == "LOAD_GLOBAL":
        return _indexed(ops, code.co_argcount + code.co_kwonlyargcount)
    if ops[0].opname == "LOAD_FAST_BORROW_LOAD_FAST_BORROW":
        return _argument_writes(ops, code.co_argcount + code.co_kwonlyargcount)
    if _receiver(ops[0]):
        if len(ops) > 5 and ops[2].opname in ("LOAD_FAST", "LOAD_FAST_BORROW"):
            return _slot_selection(code, ops)
        return _reads(ops)
    return _writes(ops)
