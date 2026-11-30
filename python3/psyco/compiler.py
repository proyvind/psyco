"""Lower supported CPython 3 instructions to guarded native operations."""

import dis

_BINARY = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "&": "bitand",
    "|": "bitor",
    "^": "bitxor",
}
_COMPARE = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
_SIMPLE = {
    "RETURN_VALUE": "ret",
    "TO_BOOL": "truth",
    "UNARY_NOT": "lnot",
    "UNARY_NEGATIVE": "neg",
    "UNARY_INVERT": "inv",
    "POP_TOP": "drop",
}
_SKIP = {"RESUME", "NOT_TAKEN", "NOP", "EXTENDED_ARG"}
_JUMPS = {
    "JUMP_BACKWARD": "jump",
    "JUMP_FORWARD": "jump",
    "POP_JUMP_IF_TRUE": "jtrue",
    "POP_JUMP_IF_FALSE": "jfalse",
}
# CO_VARARGS, CO_VARKEYWORDS, CO_GENERATOR, CO_COROUTINE and CO_ASYNC_GENERATOR.
_REJECT = 0x04 | 0x08 | 0x20 | 0x80 | 0x200
_OLD_BINARY = {}
for _name, _op in (
    ("ADD", "add"),
    ("SUBTRACT", "sub"),
    ("MULTIPLY", "mul"),
    ("AND", "bitand"),
    ("OR", "bitor"),
    ("XOR", "bitxor"),
):
    for _prefix in ("BINARY_", "INPLACE_"):
        _OLD_BINARY[_prefix + _name] = _op
_JUMPS.update(
    dict(
        (n, "jtrue" if n.endswith("TRUE") else "jfalse")
        for n in (
            "POP_JUMP_FORWARD_IF_TRUE",
            "POP_JUMP_BACKWARD_IF_TRUE",
            "POP_JUMP_FORWARD_IF_FALSE",
            "POP_JUMP_BACKWARD_IF_FALSE",
        )
    )
)
_JUMPS["JUMP_ABSOLUTE"] = "jump"
_SKIP.update(("SETUP_LOOP", "POP_BLOCK", "COPY_FREE_VARS"))


def _instructions(code):
    if hasattr(dis, "get_instructions"):
        for i in dis.get_instructions(code):
            yield (
                i.opname,
                i.arg,
                i.argval,
                i.argrepr,
                i.offset,
                getattr(i, "start_offset", i.offset),
            )
    else:
        # Through 3.3 instructions are one byte plus a 16-bit argument.
        data = code.co_code
        pos = extended = 0
        while pos < len(data):
            offset = pos
            op = data[pos]
            pos += 1
            arg = value = None
            if op >= dis.HAVE_ARGUMENT:
                arg = extended | data[pos] | (data[pos + 1] << 8)
                pos += 2
                extended = arg << 16 if op == dis.EXTENDED_ARG else 0
                if op in dis.hasconst:
                    value = code.co_consts[arg]
                elif op in dis.hascompare:
                    value = dis.cmp_op[arg]
                elif op in dis.hasname:
                    value = code.co_names[arg]
                elif op in dis.hasjrel:
                    value = pos + arg
                else:
                    value = arg
            yield dis.opname[op], arg, value, "", offset, offset


def _lower(code, floating):
    if (
        code.co_flags & _REJECT
        or not code.co_flags & 1
        or getattr(code, "co_exceptiontable", b"")
        or code.co_cellvars
        or code.co_freevars
        or code.co_nlocals + code.co_stacksize > 1024
        or len(code.co_code) > 16000
    ):
        return None
    ops, constants, offsets, fixups = [], [], {}, []
    for op, arg, value, argrepr, offset, start in _instructions(code):
        offsets[start] = offsets[offset] = len(ops)
        if op in _SKIP:
            continue
        if op == "LOAD_GLOBAL" and value == "__in_psyco__":
            ops.append(("constant", len(constants)))
            constants.append(True)
        elif op in ("LOAD_FAST", "LOAD_FAST_BORROW", "LOAD_FAST_CHECK"):
            ops.append(("load", arg))
        elif op == "STORE_FAST":
            ops.append(("store", arg))
        elif op in (
            "LOAD_FAST_LOAD_FAST",
            "LOAD_FAST_BORROW_LOAD_FAST_BORROW",
            "STORE_FAST_LOAD_FAST",
            "STORE_FAST_STORE_FAST",
        ):
            ops.append(("store" if op.startswith("STORE") else "load", arg >> 4))
            ops.append(("store" if op.endswith("STORE_FAST") else "load", arg & 15))
        elif op in (
            "LOAD_SMALL_INT",
            "LOAD_CONST",
            "LOAD_CONST_IMMORTAL",
            "RETURN_CONST",
        ):
            if floating and type(value) is not float:
                return None
            if not floating and (
                type(value) not in (int, bool) or not -(1 << 63) <= value < (1 << 63)
            ):
                return None
            ops.append(("constant", len(constants)))
            constants.append(value)
            if op == "RETURN_CONST":
                ops.append(("ret", 0))
        elif op in ("COPY", "SWAP"):
            ops.append((op.lower(), arg))
        elif op == "COMPARE_OP" and value in _COMPARE:
            ops.append((_COMPARE[value], 0))
        elif op == "BINARY_OP" and argrepr.rstrip("=") in _BINARY:
            ops.append((_BINARY[argrepr.rstrip("=")], 0))
        elif op in _OLD_BINARY:
            ops.append((_OLD_BINARY[op], 0))
        elif floating and (
            op in ("BINARY_TRUE_DIVIDE", "INPLACE_TRUE_DIVIDE")
            or (op == "BINARY_OP" and argrepr in ("/", "/="))
        ):
            ops.append(("fdiv", 0))
        elif op in _SIMPLE:
            ops.append((_SIMPLE[op], 0))
        elif op in _JUMPS or op in ("JUMP_IF_TRUE", "JUMP_IF_FALSE"):
            if op in ("JUMP_IF_TRUE", "JUMP_IF_FALSE"):
                ops.append(("copy", 1))
            if value <= offset:
                ops.append(("poll", 0))
            fixups.append((len(ops), value))
            ops.append(
                (_JUMPS.get(op, "jtrue" if op.endswith("TRUE") else "jfalse"), 0)
            )
        else:
            return None
    for idx, dest in fixups:
        if dest not in offsets:
            return None
        ops[idx] = (ops[idx][0], offsets[dest])
    if floating:
        converted = []
        for name, arg in ops:
            if name in ("add", "sub", "mul", "neg"):
                name = "f" + name
            elif name not in (
                "load",
                "constant",
                "store",
                "copy",
                "swap",
                "drop",
                "ret",
                "fdiv",
            ):
                return None
            converted.append((name, arg))
        ops = converted
    return ops, tuple(constants)


def lower(code):
    integers = _lower(code, False)
    floats = _lower(code, True)
    if integers is None and floats is None:
        return None
    return integers, floats
