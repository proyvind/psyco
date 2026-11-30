"""Psyco specializing compiler for CPython 3.15 on Linux."""

import functools
import types
import weakref

from . import _check_depth, _psyco
from .fields import lower_frame
from ._support import copy_function, functions

_psyco._set_compiler(lower_frame)
_originals = weakref.WeakKeyDictionary()
_bound = weakref.WeakKeyDictionary()


class error(Exception):
    """A callable could not be proxied or bound."""


def bind(obj, rec=None):
    """Enable specialization for calls to a function or a class's methods."""
    _check_depth(rec)
    for fn in functions(obj):
        original = fn.__code__
        pair = _bound.get(fn)
        if pair and original is pair[1]:
            continue
        if pair:
            _psyco._select(pair[1], 0)
        selected = original.replace()
        _psyco._select(selected, 1, original)
        fn.__code__ = selected
        _bound[fn] = original, selected


def unbind(obj):
    """Remove an explicit binding while preserving later code replacements."""
    for fn in functions(obj):
        pair = _bound.pop(fn, None)
        if pair is not None:
            original, selected = pair
            _psyco._select(selected, 0)
            if fn.__code__ is selected:
                fn.__code__ = original


def proxy(fn, rec=None):
    """Return a separately bound copy, preserving Python argument binding."""
    _check_depth(rec)
    if isinstance(fn, types.MethodType):
        return types.MethodType(proxy(fn.__func__, rec), fn.__self__)
    if not isinstance(fn, types.FunctionType):
        raise TypeError("expected a Python function or method")
    original = fn.__code__
    p = copy_function(fn, original.replace())
    functools.update_wrapper(p, fn)
    _psyco._select(p.__code__, 1, original)
    _originals[p] = fn
    return p


def unproxy(fn):
    if isinstance(fn, types.MethodType):
        return types.MethodType(unproxy(fn.__func__), fn.__self__)
    if fn not in _originals:
        raise error("function is not a Psyco proxy")
    return _originals[fn]


def cannotcompile(obj):
    if isinstance(obj, types.CodeType):
        _psyco._select(obj, -1)
    else:
        for fn in functions(obj):
            code = fn.__code__
            _psyco._select(code, -1)
            pair = _bound.get(fn)
            if pair and code is pair[1]:
                _psyco._select(pair[0], -1)


def full():
    """Try to specialize eligible functions at their first call."""
    _psyco._mode(1)


def profile(*, threshold=8):
    """Try specialization after the given number of calls to a code object."""
    if type(threshold) is not int or threshold < 1:
        raise ValueError("threshold must be a positive integer")
    _psyco._mode(threshold)


def stop():
    """Disable automatic selection. Explicit bindings and proxies stay active."""
    _psyco._mode(0)
