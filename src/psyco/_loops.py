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


_GROUPED = _grouped_rows.__code__
_FILTERED = _filtered_bytes.__code__


def loop_plan(code):
    template = _GROUPED if code.co_argcount == 2 else _FILTERED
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
    return "grouped_rows" if template is _GROUPED else "filtered_bytes"
