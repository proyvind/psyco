"""Psyco specializing compiler for CPython 3.15 on Linux."""

import types
import weakref

from . import _check_depth, _psyco
from ._frame_mode import error, full, profile, stop
from ._support import copy_function, functions

_originals = weakref.WeakKeyDictionary()
_bound = weakref.WeakKeyDictionary()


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
    # Match the CPython 3.15 wrapper metadata without loading functools.
    # copy_function already sets __qualname__. Keep annotations lazy.
    p.__module__ = fn.__module__
    p.__name__ = fn.__name__
    p.__doc__ = fn.__doc__
    p.__annotate__ = fn.__annotate__
    p.__type_params__ = fn.__type_params__
    p.__dict__.update(fn.__dict__)
    p.__wrapped__ = fn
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
