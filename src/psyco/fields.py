"""Lower side-effect-free field reads and simple state updates for the 3.15 frame backend."""

import dis

from .compiler import _REJECT, lower

# Each term reads a field of the first argument. Branches may only exit at RETURN_VALUE.
_NEGATE = 1
_RETURN_TRUE = 2
_RETURN_FALSE = 4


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


def lower_frame(code):
    plan = lower(code)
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
