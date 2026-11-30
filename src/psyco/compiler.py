"""Lower supported CPython 3 instructions to guarded native operations."""

import dis

_BINARY = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "/": "fdiv",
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
_SKIP = {
    "RESUME",
    "NOT_TAKEN",
    "NOP",
    "EXTENDED_ARG",
    "SETUP_LOOP",
    "POP_BLOCK",
    "COPY_FREE_VARS",
}
_JUMPS = {
    "JUMP_ABSOLUTE": "jump",
    "JUMP_BACKWARD": "jump",
    "JUMP_FORWARD": "jump",
    "POP_JUMP_IF_TRUE": "jtrue",
    "POP_JUMP_IF_FALSE": "jfalse",
    "POP_JUMP_FORWARD_IF_TRUE": "jtrue",
    "POP_JUMP_BACKWARD_IF_TRUE": "jtrue",
    "POP_JUMP_FORWARD_IF_FALSE": "jfalse",
    "POP_JUMP_BACKWARD_IF_FALSE": "jfalse",
    "JUMP_IF_TRUE": "jtrue",
    "JUMP_IF_FALSE": "jfalse",
}
# CO_VARARGS, CO_VARKEYWORDS, CO_GENERATOR, CO_COROUTINE and CO_ASYNC_GENERATOR.
_REJECT = 0x04 | 0x08 | 0x20 | 0x80 | 0x200
_OLD_BINARY = {}
for _name, _op in (
    ("ADD", "add"),
    ("SUBTRACT", "sub"),
    ("MULTIPLY", "mul"),
    ("TRUE_DIVIDE", "fdiv"),
    ("AND", "bitand"),
    ("OR", "bitor"),
    ("XOR", "bitxor"),
):
    for _prefix in ("BINARY_", "INPLACE_"):
        _OLD_BINARY[_prefix + _name] = _op

# Operations supported by the straight-line floating-point backend.
_FLOAT_OPS = {
    "load": "load",
    "constant": "constant",
    "store": "store",
    "copy": "copy",
    "swap": "swap",
    "drop": "drop",
    "ret": "ret",
    "add": "fadd",
    "sub": "fsub",
    "mul": "fmul",
    "neg": "fneg",
    "fdiv": "fdiv",
}


def _float_plan(ops, constants):
    converted = []
    for name, arg in ops:
        floating = _FLOAT_OPS.get(name)
        if floating is None:
            return None
        converted.append((floating, arg))
    return converted, constants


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


def lower(code):
    """Decode bytecode once and return the supported integer and float plans."""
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
    allow_int = allow_float = True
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
            if allow_float and type(value) is float:
                allow_int = False
            elif (
                allow_int
                and type(value) in (int, bool)
                and -(1 << 63) <= value < (1 << 63)
            ):
                allow_float = False
            else:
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
        elif op == "BINARY_OP" or op in _OLD_BINARY:
            binary = (
                _BINARY.get(argrepr.removesuffix("="))
                if op == "BINARY_OP"
                else _OLD_BINARY[op]
            )
            if binary is None:
                return None
            if binary == "fdiv":
                if not allow_float:
                    return None
                allow_int = False
            ops.append((binary, 0))
        elif op in _SIMPLE:
            ops.append((_SIMPLE[op], 0))
        elif op in _JUMPS:
            jump = _JUMPS[op]
            if op in ("JUMP_IF_TRUE", "JUMP_IF_FALSE"):
                ops.append(("copy", 1))
            elif jump != "jump" and len(ops) > block_start and ops[-1] == ("truth", 0):
                # The consuming branch already tests the integer for zero.
                ops.pop()
            if value <= instr.offset:
                ops.append(("poll", 0))
            fixups.append((len(ops), value))
            ops.append((jump, 0))
        else:
            return None
    for idx, dest in fixups:
        if dest not in offsets:
            return None
        ops[idx] = (ops[idx][0], offsets[dest])
    constants = tuple(constants)
    integers = (ops, constants) if allow_int else None
    floats = _float_plan(ops, constants) if allow_float else None
    if integers is None and floats is None:
        return None
    return integers, floats
