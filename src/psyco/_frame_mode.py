"""Automatic selection for the CPython 3.15 frame evaluator."""

from . import _psyco
from ._loops import _GROUPED, _FILTERED, loop_plan


def _compile_frame(code):
    plan = loop_plan(code)
    if plan is not None:
        return plan
    from .fields import lower_frame
    return lower_frame(code)


_psyco._set_compiler(_compile_frame, len(_GROUPED.co_code), len(_FILTERED.co_code))


class error(Exception):
    """A callable could not be proxied or bound."""


def full():
    """Try to specialize eligible functions at their first call."""
    _psyco._mode(1)


def profile(*, threshold=8):
    """Try specialization after repeated calls or on entry to a large recognized loop."""
    if type(threshold) is not int or threshold < 1:
        raise ValueError("threshold must be a positive integer")
    _psyco._mode(threshold)


def stop():
    """Disable automatic selection. Explicit bindings and proxies stay active."""
    _psyco._mode(0)
