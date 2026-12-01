"""Function-call adapter for CPython builds without the 3.15 frame backend."""

import functools
import sys
import types
import weakref
from _thread import RLock

from . import _check_depth, _psyco
from ._loops import loop_plan
from ._support import copy_function, functions


class error(Exception):
    pass


_originals = weakref.WeakKeyDictionary()
_bound = weakref.WeakKeyDictionary()
_counts = weakref.WeakKeyDictionary()
# Code objects compare by value. Binding and disabling apply to their identity.
_disabled = weakref.WeakValueDictionary()
_automatic = weakref.WeakSet()
_threshold = 0
_binding_lock = RLock()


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
    if id(code) in _disabled:
        return None
    plan = loop_plan(code)
    if plan is None:
        from .compiler import lower
        plan = lower(code)
    if plan is None:
        return None
    compiled = _psyco._compile(code, plan)
    if compiled is not None and plan == "grouped_rows":
        return functools.partial(compiled, fn.__globals__, fn.__builtins__)
    if compiled is not None:
        if plan == "filtered_bytes":
            return compiled, 0
        if isinstance(plan, tuple) and plan[0] in ("byte_loop", "byte_count"):
            return compiled, plan[1]
    return compiled


def _large_byte_sum(code, compiled, params, byte_arg):
    data = params[byte_arg]
    if type(data) is not bytes or len(data) < 4 << 20:
        return NotImplemented
    if any(type(value) is not int for i, value in enumerate(params) if i != byte_arg):
        return NotImplemented
    # All plans admitted here start at zero. Exact immutable operands allow
    # replay if a chunk overflows or monitoring is enabled between chunks.
    operands = list(params)
    total = 0
    with memoryview(data) as view:
        for start in range(0, len(data), 1 << 20):
            if _monitored(code):
                return NotImplemented
            operands[byte_arg] = view[start:start + (1 << 20)]
            part = compiled(*operands)
            if part is NotImplemented:
                return NotImplemented
            total += part
    return total


def _dispatcher(original, compiled, owner=None):
    byte_arg = None
    if isinstance(compiled, tuple):
        compiled, byte_arg = compiled
    marker = "__in_psyco__" in original.__code__.co_names
    code = original.__code__
    positional = code.co_argcount
    positional_only = code.co_posonlyargcount
    nparams = positional + code.co_kwonlyargcount
    names = code.co_varnames[:nparams]
    missing = object()

    def invoke(*args, **kwargs):
        target = invoke if owner is None else owner()
        if target is not None:
            defaults = target.__defaults__
            kwdefaults = target.__kwdefaults__
            if original.__defaults__ is not defaults:
                original.__defaults__ = defaults
            if original.__kwdefaults__ is not kwdefaults:
                original.__kwdefaults__ = kwdefaults
        if marker:
            scope = original.__builtins__
            if (
                type(scope) is not dict
                or type(original.__globals__) is not dict
                or "__in_psyco__" in original.__globals__
                or scope.get("__in_psyco__") is not False
            ):
                return original(*args, **kwargs)
        if _disabled and (
            id(code) in _disabled
            or (target is not None and id(target.__code__) in _disabled)
        ):
            return original(*args, **kwargs)
        if not _monitored(code) and len(args) <= positional:
            params = args
            if kwargs or len(args) != nparams:
                values = list(args) + [missing] * (nparams - len(args))
                for key, value in kwargs.items():
                    if type(key) is not str or key not in names:
                        return original(*args, **kwargs)
                    i = names.index(key)
                    if i < positional_only or values[i] is not missing:
                        return original(*args, **kwargs)
                    values[i] = value
                defaults = original.__defaults__
                first = (
                    positional
                    if defaults is None
                    else positional - tuple.__len__(defaults)
                )
                kwdefaults = original.__kwdefaults__
                for i in range(len(args), nparams):
                    if values[i] is missing:
                        if first <= i < positional:
                            values[i] = tuple.__getitem__(defaults, i - first)
                        elif i >= positional and kwdefaults is not None:
                            values[i] = dict.get(kwdefaults, names[i], missing)
                        if values[i] is missing:
                            return original(*args, **kwargs)
                params = values
            answer = compiled(*params)
            if answer is NotImplemented and byte_arg is not None:
                answer = _large_byte_sum(code, compiled, params, byte_arg)
            if answer is not NotImplemented:
                return answer
        return original(*args, **kwargs)

    invoke.__defaults__ = original.__defaults__
    invoke.__kwdefaults__ = original.__kwdefaults__

    if owner is None:
        # Give each proxy a code object that cannotcompile() can select independently.
        invoke.__code__ = invoke.__code__.replace()
    return invoke


def _trampoline(dispatch):
    # A literal callable needs no name in the application's globals.
    def template(*args, **kwargs):
        target = "PSYCO_CALL"
        return target(*args, **kwargs)

    code = template.__code__
    consts = tuple(dispatch if x == "PSYCO_CALL" else x for x in code.co_consts)
    return code.replace(co_consts=consts)


def proxy(fn, rec=None):
    _check_depth(rec)
    if isinstance(fn, types.MethodType):
        return types.MethodType(proxy(fn.__func__, rec), fn.__self__)
    if not isinstance(fn, types.FunctionType):
        raise TypeError("expected a Python function")
    compiled = _specialize(fn)
    p = copy_function(fn, fn.__code__)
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


def _bind(fn, automatic):
    pair = _bound.get(fn)
    if pair:
        if fn.__code__ is pair[1]:
            if not automatic:
                _automatic.discard(fn)
            return
        _unbind(fn)
    compiled = _specialize(fn)
    if compiled is None:
        return
    original = copy_function(fn, fn.__code__)
    invoke = _dispatcher(original, compiled, weakref.ref(fn))
    trampoline = _trampoline(invoke)
    fn.__code__ = trampoline
    _bound[fn] = original, trampoline
    if automatic:
        _automatic.add(fn)


def bind(obj, rec=None):
    _check_depth(rec)
    with _binding_lock:
        for fn in functions(obj):
            _bind(fn, automatic=False)


def _unbind(fn):
    _automatic.discard(fn)
    pair = _bound.pop(fn, None)
    if pair and fn.__code__ is pair[1]:
        fn.__code__ = pair[0].__code__


def unbind(obj):
    with _binding_lock:
        for fn in functions(obj):
            _unbind(fn)


def cannotcompile(obj):
    with _binding_lock:
        if isinstance(obj, types.CodeType):
            _disabled[id(obj)] = obj
            return
        for fn in functions(obj):
            pair = _bound.get(fn)
            code = pair[0].__code__ if pair and fn.__code__ is pair[1] else fn.__code__
            _disabled[id(code)] = code
            _unbind(fn)


def _discover(frame, event, arg):
    if event != "call" or not _threshold:
        return
    code = frame.f_code
    fn = dict.get(frame.f_globals, code.co_name)
    if not isinstance(fn, types.FunctionType) or fn.__code__ is not code:
        return
    module = fn.__module__
    if type(module) is str and (module == "psyco" or module.startswith("psyco.")):
        return
    with _binding_lock:
        if not _threshold or fn.__code__ is not code:
            return
        pair = _bound.get(fn)
        if pair:
            if code is pair[1]:
                return
            _unbind(fn)
            _counts.pop(fn, None)
        hits = _counts.get(fn, 0)
        if hits < 0:
            return
        hits += 1
        _counts[fn] = hits
        if hits >= _threshold:
            _counts[fn] = -1
            _bind(fn, automatic=True)


def profile(*, threshold=8):
    global _threshold
    if type(threshold) is not int or threshold < 1:
        raise ValueError("expected a positive threshold")
    if sys.getprofile() not in (None, _discover):
        raise error("another profiler is active")
    with _binding_lock:
        sys.setprofile(_discover)
        _threshold = threshold


def full():
    profile(threshold=1)


def stop():
    global _threshold
    with _binding_lock:
        _threshold = 0
        if sys.getprofile() is _discover:
            sys.setprofile(None)
        for fn in list(_automatic):
            _unbind(fn)
        _counts.clear()
