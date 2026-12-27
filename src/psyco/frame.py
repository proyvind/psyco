"""Psyco specializing compiler for CPython 3.15 on Linux."""

import types
from _weakref import ref

from . import _check_depth, _psyco
from ._frame_mode import error, full, profile, stop
from ._support import copy_function, functions

# Both tables only have function keys and are never iterated. Use bare
# weak references to avoid importing weakref and its ABCs on first use.
_originals = {}
_bound = {}


def _discard_original(key, table=_originals):
    table.pop(key, None)


def _discard_binding(key, table=_bound):
    table.pop(key, None)


def bind(obj, rec=None):
    """Enable specialization for calls to a function or a class's methods."""
    _check_depth(rec)
    for fn in functions(obj):
        original = fn.__code__
        pair = _bound.get(ref(fn))
        if pair and original is pair[1]:
            continue
        if pair:
            _psyco._select(pair[1], 0)
        selected = original.replace()
        _psyco._select(selected, 1, original)
        fn.__code__ = selected
        _bound[ref(fn, _discard_binding)] = original, selected


def unbind(obj):
    """Remove an explicit binding while preserving later code replacements."""
    for fn in functions(obj):
        pair = _bound.pop(ref(fn), None)
        if pair is not None:
            original, selected = pair
            _psyco._select(selected, 0)
            if fn.__code__ is selected:
                fn.__code__ = original


def proxy(fn, rec=None):
    """Return a separately bound copy, preserving Python argument binding."""
    if rec is not None:
        _check_depth(rec)
    bound = None
    if isinstance(fn, types.MethodType):
        # Preserve recursive validation for explicit depth and unusual wrappers.
        if (rec is not None or type(fn) is not types.MethodType
                or type(fn.__func__) is not types.FunctionType):
            return types.MethodType(proxy(fn.__func__, rec), fn.__self__)
        bound = fn
        fn = fn.__func__
    elif not isinstance(fn, types.FunctionType):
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
    _originals[ref(p, _discard_original)] = fn
    if bound is not None:
        return types.MethodType(p, bound.__self__)
    return p


def unproxy(fn):
    if type(fn) is types.FunctionType:
        original = _originals.get(ref(fn))
        if original is not None:
            return original
    elif isinstance(fn, types.MethodType):
        func = fn.__func__
        if type(func) is types.FunctionType:
            original = _originals.get(ref(func))
            if original is not None:
                return types.MethodType(original, fn.__self__)
        else:
            # MethodType can wrap another method or an arbitrary callable.
            return types.MethodType(unproxy(func), fn.__self__)
    raise error("function is not a Psyco proxy")


def cannotcompile(obj):
    if isinstance(obj, types.CodeType):
        _psyco._select(obj, -1)
    else:
        for fn in functions(obj):
            code = fn.__code__
            _psyco._select(code, -1)
            pair = _bound.get(ref(fn))
            if pair and code is pair[1]:
                _psyco._select(pair[0], -1)
