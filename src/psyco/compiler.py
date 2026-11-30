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


def _store_local(ops, constants, index, block_start):
    # No jump may enter the middle of a fused update.
    if len(ops) - block_start >= 3 and ops[-3] == ("load", index):
        source, slot = ops[-2]
        arithmetic = ops[-1][0]
        if source == "constant" and arithmetic in ("add", "sub"):
            value = constants[slot]
            if type(value) is int and value == 1:
                update = "inc_local" if arithmetic == "add" else "dec_local"
                ops[-3:] = [(update, index)]
                return
    ops.append(("store", index))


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
    block_start = 0
    for instr in dis.get_instructions(code):
        if instr.is_jump_target:
            block_start = len(ops)
        op, arg, value, argrepr = instr.opname, instr.arg, instr.argval, instr.argrepr
        start = getattr(instr, "start_offset", instr.offset)
        offsets[start] = offsets[instr.offset] = len(ops)
        if op in _SKIP:
            continue
        if op == "LOAD_GLOBAL" and value == "__in_psyco__":
            ops.append(("constant", len(constants)))
            constants.append(True)
        elif op in ("LOAD_FAST", "LOAD_FAST_BORROW", "LOAD_FAST_CHECK"):
            ops.append(("load", arg))
        elif op == "STORE_FAST":
            _store_local(ops, constants, arg, block_start)
        elif op in (
            "LOAD_FAST_LOAD_FAST",
            "LOAD_FAST_BORROW_LOAD_FAST_BORROW",
            "STORE_FAST_LOAD_FAST",
            "STORE_FAST_STORE_FAST",
        ):
            if op.startswith("STORE"):
                _store_local(ops, constants, arg >> 4, block_start)
            else:
                ops.append(("load", arg >> 4))
            if op.endswith("STORE_FAST"):
                _store_local(ops, constants, arg & 15, block_start)
            else:
                ops.append(("load", arg & 15))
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
        elif op == "DUP_TOP":
            ops.append(("copy", 1))
        elif op == "ROT_THREE":
            # Python 3.10 rotates [a, b, c] into [c, a, b].
            ops.extend((("swap", 3), ("swap", 2)))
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
            elif _JUMPS[op] in ("jtrue", "jfalse") and len(ops) > block_start:
                # The consuming branch already tests the integer for zero.
                if ops[-1] == ("truth", 0):
                    ops.pop()
            if value <= instr.offset:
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
