"""Lower supported CPython 3 instructions to guarded native operations."""

import dis
from functools import lru_cache

from ._support import _UNSUPPORTED_CODE_FLAGS

_BINARY = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "//": "floordiv",
    "%": "mod",
    "**": "power",
    "/": "fdiv",
    "&": "bitand",
    "|": "bitor",
    "^": "bitxor",
    "<<": "lshift",
    ">>": "rshift",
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
_OLD_BINARY = {}
for _name, _op in (
    ("ADD", "add"),
    ("SUBTRACT", "sub"),
    ("MULTIPLY", "mul"),
    ("TRUE_DIVIDE", "fdiv"),
    ("FLOOR_DIVIDE", "floordiv"),
    ("MODULO", "mod"),
    ("POWER", "power"),
    ("AND", "bitand"),
    ("OR", "bitor"),
    ("XOR", "bitxor"),
    ("LSHIFT", "lshift"),
    ("RSHIFT", "rshift"),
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


@lru_cache(maxsize=64)
def _slot_selection_code(compares, return_self):
    # The compiler may duplicate a store and return across the final branch.
    # Ask this interpreter to lower the entire control flow. Only synthetic
    # identifiers and the four validated comparison operators enter the text.
    lines = ["def select(a, b):"]
    for i, op in enumerate(compares):
        if op not in ("<", "<=", ">", ">="):
            raise ValueError(op)
        left, right = f"a.f{i}", f"b.f{i}"
        lines.append(f"    {left} = {left} if {left} {op} {right} else {right}")
    lines.append("    return a" if return_self else "    return None")
    return compile("\n".join(lines), "<psyco slot selection>", "exec").co_consts[0].co_code


def _float_plan(ops, constants):
    converted = []
    for name, arg in ops:
        floating = _FLOAT_OPS.get(name)
        if floating is None:
            return None
        converted.append((floating, arg))
    return converted, constants


def _float_variant_with_int_constants(ops, constants, nargs):
    # Entry guards give every argument an exact float. Integer literals may
    # travel through locals, but never perform arithmetic until an operand
    # is a float. Returning an integer literal or negating an integer zero
    # after promotion would change Python's result type or signed zero.
    if (len(ops) > 64 or ops[-1:] != [("ret", 0)] or not constants or
            any(type(n) is not float and
                (type(n) is not int or abs(n) > 2**53) for n in constants)):
        return None
    stack = []
    local_float = dict.fromkeys(range(nargs), True)
    for op, arg in ops[:-1]:
        if op == "load" and arg in local_float:
            stack.append(local_float[arg])
        elif op == "constant":
            stack.append(type(constants[arg]) is float)
        elif op == "store" and stack:
            local_float[arg] = stack.pop()
        elif op == "copy" and 0 < arg <= len(stack):
            # COPY duplicates a stack entry without promoting its type.
            stack.append(stack[-arg])
        elif op == "swap" and 0 < arg <= len(stack):
            stack[-1], stack[-arg] = stack[-arg], stack[-1]
        elif op == "drop" and stack:
            stack.pop()
        elif op == "neg" and stack and stack[-1]:
            pass
        elif op in ("add", "sub", "mul", "fdiv") and len(stack) >= 2:
            right = stack.pop()
            if not (right or stack[-1]):
                return None
            stack[-1] = True
        else:
            return None
    if stack == [True]:
        return _float_plan(ops, tuple(map(float, constants)))
    return None


def _mixed_plan(ops, constants, nargs):
    """Keep integral subexpressions exact until Python promotes them."""
    if len(ops) > 64 or ops[-1:] != [("ret", 0)]:
        return None
    # With a single terminal division and integer-only inputs, every path
    # stays integral until the last two operands are on the stack. Branches
    # targeting the division now land on its first guard at the same index.
    # Reject other exits and jumps bypassing the guards. The native verifier
    # still checks stack depth and control flow before emission.
    if (ops[-2:] == [("fdiv", 0), ("ret", 0)]
            and all(type(c) in (int, bool) for c in constants)
            and all(op not in ("ret", "fdiv") and
                    (op not in ("jump", "jtrue", "jfalse") or arg <= len(ops) - 2)
                    for op, arg in ops[:-2])):
        guards = [("float_left", 0), ("float_top", 0)]
        return ops[:-2] + guards + ops[-2:], constants, "mixed"

    stack = []
    local_float = dict.fromkeys(range(nargs), False)
    result = []
    for op, arg in ops[:-1]:
        if op == "load" and arg in local_float:
            stack.append(local_float[arg])
        elif op == "constant":
            stack.append(type(constants[arg]) is float)
        elif op == "store" and stack:
            local_float[arg] = stack.pop()
        elif op == "copy" and 0 < arg <= len(stack):
            # COPY duplicates a stack entry without promoting its type.
            stack.append(stack[-arg])
        elif op == "swap" and 0 < arg <= len(stack):
            stack[-1], stack[-arg] = stack[-arg], stack[-1]
        elif op == "drop" and stack:
            stack.pop()
        elif op == "neg" and stack:
            op = "fneg" if stack[-1] else op
        elif op == "square" and stack and not stack[-1]:
            pass
        elif op in ("add", "sub", "mul", "fdiv", "rshift", "bitand") and len(stack) >= 2:
            right = stack.pop()
            left = stack[-1]
            if left or right or op == "fdiv":
                if op in ("rshift", "bitand"):
                    return None
                if not left:
                    result.append(("float_left", 0))
                if not right:
                    result.append(("float_top", 0))
                op = _FLOAT_OPS[op]
                stack[-1] = True
        else:
            return None
        result.append((op, arg))
    if stack != [True]:
        return None
    result.append(("ret", 0))
    return result, constants, "mixed"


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


def _reduction(ops, constants, nargs):
    # Match the entire control-flow graph, including both loop targets.
    # CPython 3.12+ adds iterator cleanup at the exit.
    if len(constants) != 1:
        if (nargs == 1 and any(poly in constants for poly in _CRC_POLYNOMIALS)
                and all(type(value) is int for value in constants)):
            crc_ops, modes = _crc_patterns()
            mode = modes.get(tuple(constants)) if ops == crc_ops else None
            if mode is not None:
                return "reduction", 0, 0, mode
        return None
    if len(ops) < 14 or type(constants[0]) is not int:
        return None
    accumulator, iterable, item = ops[1][1], ops[2][1], ops[5][1]
    if iterable >= nargs or min(accumulator, item) < nargs or accumulator == item:
        return None
    if ops[8:9] == [("square", 0)]:
        mode, transform = 4, ops[8:9]
    elif ops[8:10] == [("load", item), ("mul", 0)]:
        mode, transform = 4, ops[8:10]
    elif ops[8:9] == [("bit_count", 0)]:
        mode, transform = 2, ops[8:9]
    else:
        mode, transform = 1, []
    operation = ops[8 + len(transform)][0]
    if operation not in ("add", "sub") and not (operation == "bitxor" and not transform):
        return None
    exit_index = 12 + len(transform)
    if ops[:exit_index] != [
        ("constant", 0), ("store", accumulator), ("load", iterable), ("iter", 0),
        ("for_next", exit_index), ("store", item), ("load", accumulator), ("load", item), *transform,
        (operation, 0), ("store", accumulator), ("poll", 0), ("jump", 4),
    ]:
        return None
    if ops[exit_index:-2] not in ([], [("end_for", 0)], [("end_for", 0), ("drop", 0)]):
        return None
    if ops[-2:] != [("load", accumulator), ("ret", 0)]:
        return None
    if operation == "bitxor":
        return "reduction", iterable, constants[0], 3
    return "reduction", iterable, constants[0], mode if operation == "add" else -mode


def _lower(code, match_reduction, *, mixed_negative_divisor=True):
    if (
        code.co_flags & _UNSUPPORTED_CODE_FLAGS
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
    has_negative_divisor = False
    block_start = 0
    iterates = False
    pending_method = None
    for instr in dis.get_instructions(code):
        if instr.is_jump_target:
            block_start = len(ops)
        op, arg, value, argrepr = instr.opname, instr.arg, instr.argval, instr.argrepr
        start = getattr(instr, "start_offset", instr.offset)
        offsets[start] = offsets[instr.offset] = len(ops)
        if op in _SKIP:
            continue
        if pending_method:
            if instr.is_jump_target or arg != 0:
                return None
            if op == "PRECALL":
                continue
            if op not in ("CALL", "CALL_METHOD"):
                return None
            ops.append((pending_method, 0))
            pending_method = None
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
            "LOAD_COMMON_CONSTANT",
            "LOAD_CONST",
            "LOAD_CONST_IMMORTAL",
            "RETURN_CONST",
        ):
            if type(value) is float:
                allow_int = False
            elif (
                type(value) in (int, bool)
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
        elif op == "ROT_TWO":
            ops.append(("swap", 2))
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
                allow_int = False
            elif binary == "power":
                if len(ops) <= block_start or ops[-1] != ("constant", len(constants) - 1):
                    return None
                exponent = constants[-1]
                if type(exponent) is not int or exponent != 2:
                    return None
                constants.pop()
                ops[-1] = ("square", 0)
                allow_float = False
                continue
            elif binary in ("floordiv", "mod"):
                if len(ops) <= block_start or ops[-1][0] != "constant":
                    return None
                slot = ops[-1][1]
                divisor = constants[slot]
                if type(divisor) is not int or not divisor:
                    return None
                magnitude = abs(divisor)
                if magnitude & (magnitude - 1):
                    return None
                # Reflect the dividend for a negative divisor. Checked negation
                # falls back to Python if the dividend is the smallest int64.
                if divisor < 0:
                    has_negative_divisor = True
                    ops.insert(len(ops) - 1, ("neg", 0))
                # Arithmetic shift rounds down. The remainder has the sign of
                # the divisor, so reflect the masked result for a negative one.
                if binary == "floordiv":
                    constants[slot] = magnitude.bit_length() - 1
                    binary = "rshift"
                else:
                    constants[slot] = magnitude - 1
                    binary = "bitand"
                    if divisor < 0:
                        ops.extend((("bitand", 0), ("neg", 0)))
                        allow_float = False
                        continue
                allow_float = False
            if binary == "bitand" and len(ops) - block_start >= 3:
                # Fuse only within one basic block and only repeated loads
                # of the very same local, whose type the native entry guards.
                if ops[-1] == ("neg", 0) and ops[-3] == ops[-2] and ops[-2][0] == "load":
                    ops[-2:] = [("isolate_low", 0)]
                    continue
                if (len(ops) - block_start >= 4 and ops[-1] == ("sub", 0)
                        and ops[-2][0] == "constant" and ops[-4] == ops[-3]
                        and ops[-3][0] == "load" and type(constants[ops[-2][1]]) is int
                        and constants[ops[-2][1]] == 1):
                    ops[-3:] = [("clear_low", 0)]
                    continue
            ops.append((binary, 0))
        elif op in ("LOAD_METHOD", "LOAD_ATTR") and value in ("bit_count", "bit_length"):
            if not allow_int or (op == "LOAD_ATTR" and not arg & 1):
                return None
            allow_float = False
            pending_method = value
        elif op == "GET_ITER":
            if iterates or len(ops) != 3:
                return None
            iterates = True
            ops.append(("iter", 0))
        elif op == "FOR_ITER" and iterates:
            fixups.append((len(ops), value))
            ops.append(("for_next", 0))
        elif op in ("END_FOR", "POP_ITER") and iterates:
            ops.append(("end_for" if op == "END_FOR" else "drop", 0))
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
    if pending_method:
        return None
    for idx, dest in fixups:
        if dest not in offsets:
            return None
        ops[idx] = (ops[idx][0], offsets[dest])
    if iterates:
        return match_reduction(ops, constants, code.co_argcount + code.co_kwonlyargcount)
    constants = tuple(constants)
    integers = (ops, constants) if allow_int else None
    if allow_float:
        floats = _float_plan(ops, constants)
    else:
        # True division rules out an integer result, but exact integer
        # literals can still be promoted when the arguments are floats.
        floats = _float_variant_with_int_constants(ops, constants, code.co_argcount + code.co_kwonlyargcount)
    if not allow_int and (mixed_negative_divisor or not has_negative_divisor):
        integers = _mixed_plan(ops, constants, code.co_argcount + code.co_kwonlyargcount)
    if integers is None and floats is None:
        return None
    return integers, floats


def _crc_loop(data):
    crc = 0xffffffff
    for byte in data:
        crc ^= byte
        bits = 8
        while bits:
            crc = (crc >> 1) ^ (0xedb88320 & -(crc & 1))
            bits -= 1
    return crc ^ 0xffffffff


_CRC_POLYNOMIALS = 0xedb88320, 0x82f63b78


def _crc_template(ops, constants, nargs):
    # Back edges and iterator cleanup differ between minors. Match the entire
    # graph for this interpreter, allowing only the reflected generator to vary.
    ieee = tuple(constants)
    reflected_ieee, reflected_castagnoli = _CRC_POLYNOMIALS
    castagnoli = tuple(reflected_castagnoli if v == reflected_ieee else v for v in ieee)
    return ops, {ieee: 5, castagnoli: 6}


@lru_cache(maxsize=1)
def _crc_patterns():
    return _lower(_crc_loop.__code__, _crc_template) or (None, {})


def lower(code, *, mixed_negative_divisor=True):
    """Decode bytecode once and return the supported native plans."""
    return _lower(code, _loop_reduction, mixed_negative_divisor=mixed_negative_divisor)


def _loop_reduction(ops, constants, nargs):
    plan = _reduction(ops, constants, nargs)
    if plan is not None or not constants:
        return plan
    from ._byte_loop import byte_loop
    return byte_loop(ops, constants, nargs)
