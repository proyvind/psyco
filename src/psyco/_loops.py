"""Whole-loop patterns compiled by this interpreter, including its jump targets."""


def _grouped_rows(rows, wanted):
    totals = {}
    for category, status, amount in rows:
        if status == wanted:
            totals[category] = totals.get(category, 0) + int(amount)
    return totals


def _filtered_bytes(data, minimum, scale):
    total = 0
    for b in data:
        if b >= minimum:
            total += b * scale
    return total


def _scaled_tuple(values, i, stop, scale):
    total = 0
    while i < stop:
        total += values[i] * scale
        i += 1
    return total


def _scaled_items(values, scale):
    total = 0
    for item in values:
        total += item * scale
    return total


# This common case can use the same verified plan without importing dis.
_SCALED_ITEMS = (_scaled_items.__code__, ("byte_loop", 0, (), None, (1, 0), 1))
_GROUPED = _grouped_rows.__code__
_FILTERED = _filtered_bytes.__code__
_SCALED = _scaled_tuple.__code__
_TEMPLATES = {2: (_GROUPED, "grouped_rows"), 3: (_FILTERED, "filtered_bytes"),
              4: (_SCALED, "scaled_tuple")}


def loop_plan(code):
    match = _SCALED_ITEMS if code.co_argcount == 2 and not code.co_names else _TEMPLATES.get(code.co_argcount)
    if match is None:
        return None
    template, plan = match
    if (code.co_argcount != template.co_argcount or code.co_kwonlyargcount
            or code.co_nlocals != template.co_nlocals or code.co_stacksize != template.co_stacksize
            or not code.co_flags & 1 or code.co_flags & (0x04 | 0x08 | 0x20 | 0x80 | 0x100 | 0x200)
            or code.co_cellvars or code.co_freevars or getattr(code, "co_exceptiontable", b"")
            or code.co_names != template.co_names or code.co_code != template.co_code):
        return None
    # Comparing constants by value alone would accept False or 0.0 as the seed.
    if len(code.co_consts) != len(template.co_consts):
        return None
    for actual, expected in zip(code.co_consts, template.co_consts):
        if type(actual) is not type(expected) or actual != expected:
            return None
    return plan
