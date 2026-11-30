"""Function-call adapter for CPython versions preceding the 3.15 frame backend."""

import builtins
import functools
import sys
import types
import weakref

from . import _check_depth, _psyco
from .compiler import lower


class error(Exception):
    pass


_originals = weakref.WeakKeyDictionary()
_bound = weakref.WeakKeyDictionary()
_counts = weakref.WeakKeyDictionary()
_disabled = set()
_threshold = 0


def _targets(obj):
    if isinstance(obj, types.MethodType):
        obj = obj.__func__
    if isinstance(obj, types.FunctionType):
        return (obj,)
    if isinstance(obj, (type, types.ModuleType)):
        out = []
        for fn in vars(obj).values():
            if isinstance(fn, (classmethod, staticmethod)):
                fn = fn.__get__(None, obj)
                if isinstance(fn, types.MethodType):
                    fn = fn.__func__
            if isinstance(fn, types.FunctionType):
                out.append(fn)
        return out
    raise TypeError("expected a function, method, class or module")


def _monitored(code):
    if sys.gettrace() or (sys.getprofile() not in (None, _discover)):
        return True
    monitoring = getattr(sys, "monitoring", None)
    if monitoring is not None:
        for i in range(6):
            if monitoring.get_tool(i) is not None and (
                monitoring.get_events(i) or monitoring.get_local_events(i, code)
            ):
                return True
    return False


def _specialize(fn):
    code = fn.__code__
    if code in _disabled:
        return None
    plan = lower(code)
    return None if plan is None else _psyco._compile(code, plan)


def _bare_copy(fn):
    other = types.FunctionType(
        fn.__code__, fn.__globals__, fn.__name__, fn.__defaults__, fn.__closure__
    )
    other.__kwdefaults__ = fn.__kwdefaults__
    return other


def _dispatcher(original, compiled, owner=None):
    marker = "__in_psyco__" in original.__code__.co_names
    code = original.__code__
    positional = code.co_argcount
    positional_only = getattr(code, "co_posonlyargcount", 0)
    nparams = positional + code.co_kwonlyargcount
    names = code.co_varnames[:nparams]
    missing = object()

    def invoke(*args, **kwargs):
        target = invoke if owner is None else owner()
        if target is not None:
            original.__defaults__ = target.__defaults__
            original.__kwdefaults__ = target.__kwdefaults__
        if marker:
            scope = getattr(
                original,
                "__builtins__",
                original.__globals__.get("__builtins__", builtins),
            )
            if isinstance(scope, types.ModuleType):
                scope = vars(scope)
            if (
                "__in_psyco__" in original.__globals__
                or scope.get("__in_psyco__") is not False
            ):
                return original(*args, **kwargs)
        if code not in _disabled and not _monitored(code) and len(args) <= positional:
            params = args
            if kwargs or len(args) != nparams:
                values = list(args) + [missing] * (nparams - len(args))
                for key, value in kwargs.items():
                    if key not in names:
                        return original(*args, **kwargs)
                    i = names.index(key)
                    if i < positional_only or values[i] is not missing:
                        return original(*args, **kwargs)
                    values[i] = value
                defaults = original.__defaults__ or ()
                first = positional - len(defaults)
                for i in range(len(args), nparams):
                    if values[i] is missing:
                        if first <= i < positional:
                            values[i] = defaults[i - first]
                        elif i >= positional:
                            values[i] = (original.__kwdefaults__ or {}).get(
                                names[i], missing
                            )
                        if values[i] is missing:
                            return original(*args, **kwargs)
                params = values
            answer = compiled(*params)
            if answer is not NotImplemented:
                return answer
        return original(*args, **kwargs)

    invoke.__defaults__ = original.__defaults__
    invoke.__kwdefaults__ = original.__kwdefaults__
    return invoke


def _trampoline(dispatch):
    # A literal callable needs no name in the application's globals.
    def template(*args, **kwargs):
        target = "PSYCO_CALL"
        return target(*args, **kwargs)

    code = template.__code__
    consts = tuple(dispatch if x == "PSYCO_CALL" else x for x in code.co_consts)
    if hasattr(code, "replace"):
        return code.replace(co_consts=consts)
    return types.CodeType(
        code.co_argcount,
        code.co_kwonlyargcount,
        code.co_nlocals,
        code.co_stacksize,
        code.co_flags,
        code.co_code,
        consts,
        code.co_names,
        code.co_varnames,
        code.co_filename,
        code.co_name,
        code.co_firstlineno,
        code.co_lnotab,
        code.co_freevars,
        code.co_cellvars,
    )


def proxy(fn, rec=None):
    _check_depth(rec)
    if isinstance(fn, types.MethodType):
        return types.MethodType(proxy(fn.__func__, rec), fn.__self__)
    if not isinstance(fn, types.FunctionType):
        raise TypeError("expected a Python function")
    compiled = _specialize(fn)
    p = _bare_copy(fn)
    if compiled is not None:
        p = _dispatcher(p, compiled)
    functools.update_wrapper(p, fn)
    _originals[p] = fn
    return p


def unproxy(fn):
    if isinstance(fn, types.MethodType):
        return types.MethodType(unproxy(fn.__func__), fn.__self__)
    if fn not in _originals:
        raise error("function is not a Psyco proxy")
    return _originals[fn]


def bind(obj, rec=None):
    _check_depth(rec)
    for fn in _targets(obj):
        if fn in _bound:
            continue
        compiled = _specialize(fn)
        if compiled is None:
            continue
        original = _bare_copy(fn)
        trampoline = _trampoline(_dispatcher(original, compiled, weakref.ref(fn)))
        fn.__code__ = trampoline
        _bound[fn] = original, trampoline


def unbind(obj):
    for fn in _targets(obj):
        pair = _bound.pop(fn, None)
        if pair and fn.__code__ is pair[1]:
            fn.__code__ = pair[0].__code__


def cannotcompile(obj):
    if isinstance(obj, types.CodeType):
        _disabled.add(obj)
    else:
        for fn in _targets(obj):
            pair = _bound.get(fn)
            _disabled.add(pair[0].__code__ if pair else fn.__code__)
            unbind(fn)


def _discover(frame, event, arg):
    if event != "call" or not _threshold:
        return
    code = frame.f_code
    fn = frame.f_globals.get(code.co_name)
    if (
        not isinstance(fn, types.FunctionType)
        or fn.__code__ is not code
        or fn in _bound
    ):
        return
    module = fn.__module__ or ""
    if module == "psyco" or module.startswith("psyco."):
        return
    hits = _counts.get(fn, 0)
    if hits < 0:
        return
    hits += 1
    _counts[fn] = hits
    if hits >= _threshold:
        _counts[fn] = -1
        bind(fn)


def profile(*, threshold=8):
    global _threshold
    if type(threshold) is not int or threshold < 1:
        raise ValueError("expected a positive threshold")
    if sys.getprofile() not in (None, _discover):
        raise error("another profiler is active")
    _threshold = threshold
    sys.setprofile(_discover)


def full():
    profile(threshold=1)


def stop():
    global _threshold
    _threshold = 0
    if sys.getprofile() is _discover:
        sys.setprofile(None)
