"""Function-call adapter for CPython builds without the 3.15 frame backend."""

import functools
import sys
import types
import weakref
from _thread import RLock

from . import _check_depth, _profile_globals, _psyco
from ._loops import loop_plan
from ._support import copy_function, functions


class error(Exception):
    pass


_originals = weakref.WeakKeyDictionary()
_bound = weakref.WeakKeyDictionary()
_counts = weakref.WeakKeyDictionary()
# Code objects compare by value. Binding and disabling apply to their identity.
# Most programs never call cannotcompile(). Avoid a Python-level
# WeakValueDictionary.__len__ on every invocation until the first exclusion.
_disabled = None
_automatic = weakref.WeakSet()
_threshold = 0
_scope = None
_binding_lock = RLock()
_legacy_monitoring = sys.version_info < (3, 14)


def _monitored(code):
    # Observer objects can define arbitrary __bool__ and __eq__ methods.
    profile = sys.getprofile()
    if sys.gettrace() is not None or (profile is not None and profile is not _discover):
        return True
    monitoring = getattr(sys, "monitoring", None)
    if monitoring is not None:
        if _legacy_monitoring:
            # Until 3.14, free_tool_id() leaves events and callbacks active.
            events = monitoring.get_events
            if events(0) or events(1) or events(2) or events(3) or events(4) or events(5):
                return True
            local = monitoring.get_local_events
            return bool(local(0, code) or local(1, code) or local(2, code)
                        or local(3, code) or local(4, code) or local(5, code))
        # The six public PEP 669 tool slots are usually empty. Probe them on
        # every call so tools attached after compilation take effect at once.
        tool = monitoring.get_tool
        if (tool(0) is None and tool(1) is None and tool(2) is None
                and tool(3) is None and tool(4) is None and tool(5) is None):
            return False
        for i in range(6):
            if tool(i) is not None and (
                monitoring.get_events(i) or monitoring.get_local_events(i, code)
            ):
                return True
    return False


def _specialize(fn, plan=None):
    code = fn.__code__
    if _disabled is not None and id(code) in _disabled:
        return None
    if plan is None:
        plan = loop_plan(code)
    if plan is None:
        from .compiler import lower
        # The portable VM and call adapter cost more than interpreting these
        # short mixed expressions. Integer-only loops still benefit.
        plan = lower(code, mixed_negative_divisor=False)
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
    is_view = type(data) is memoryview
    if not is_view and (type(data) is not bytes or len(data) < 4 << 20):
        return NotImplemented
    if any(type(value) is not int for i, value in enumerate(params) if i != byte_arg):
        return NotImplemented
    # A sibling preserves the exact slice and pins its storage between calls.
    # A read-only view can still alias mutable bytes, so check the exporter.
    try:
        snapshot = memoryview(data)
    except ValueError:
        return NotImplemented
    with snapshot as view:
        if is_view and (type(view.obj) is not bytes or view.ndim != 1 or
                        view.format not in ("B", "@B") or view.strides != (1,) or view.nbytes < 4 << 20):
            return NotImplemented
        # Zero-seed sums can replay if a chunk overflows or monitoring starts.
        operands = list(params)
        total = 0
        for start in range(0, len(view), 1 << 20):
            if _monitored(code):
                return NotImplemented
            operands[byte_arg] = view[start:start + (1 << 20)]
            part = compiled(*operands)
            if part is NotImplemented:
                return NotImplemented
            total += part
        if is_view:
            # Releasing the caller's view during a batch invalidates iteration.
            try:
                data.nbytes
            except ValueError:
                return NotImplemented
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
    keyword_indices = None

    def invoke(*args, **kwargs):
        nonlocal keyword_indices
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
                if kwargs:
                    if keyword_indices is None:
                        indices = {}
                        for i, name in enumerate(names):
                            if type(name) is not str:
                                return original(*args, **kwargs)
                            # Preserve CPython's first matching position.
                            indices.setdefault(name, i)
                        keyword_indices = indices
                    for key, value in kwargs.items():
                        if type(key) is not str:
                            return original(*args, **kwargs)
                        i = keyword_indices.get(key, -1)
                        if i < positional_only or values[i] is not missing:
                            return original(*args, **kwargs)
                        values[i] = value
                if len(args) + len(kwargs) < nparams:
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


def _bind(fn, automatic, plan=None):
    pair = _bound.get(fn)
    if pair:
        if fn.__code__ is pair[1]:
            if not automatic:
                _automatic.discard(fn)
            return
        _unbind(fn)
    compiled = _specialize(fn, plan)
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
    global _disabled
    with _binding_lock:
        if _disabled is None:
            _disabled = weakref.WeakValueDictionary()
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
    scope = _scope
    if scope is not None and frame.f_globals is not scope:
        return
    code = frame.f_code
    fn = dict.get(frame.f_globals, code.co_name)
    if not isinstance(fn, types.FunctionType) or fn.__code__ is not code:
        return
    module = fn.__module__
    if type(module) is str and (module == "psyco" or module.startswith("psyco.")):
        return
    with _binding_lock:
        if not _threshold or fn.__code__ is not code or (_scope is not None and fn.__globals__ is not _scope):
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


def profile(*, threshold=8, module=None):
    global _threshold, _scope
    if type(threshold) is not int or threshold < 1:
        raise ValueError("expected a positive threshold")
    profiler = sys.getprofile()
    if profiler is not None and profiler is not _discover:
        raise error("another profiler is active")
    scope = _profile_globals(module)
    with _binding_lock:
        sys.setprofile(_discover)
        if scope is not _scope:
            _scope = scope
            if scope is not None:
                for fn in list(_automatic):
                    if fn.__globals__ is not scope:
                        _unbind(fn)
            _counts.clear()
        _threshold = threshold
        if scope is not None:
            # A profile callback cannot redirect the frame already entered.
            # Bind known data loops before the script calls them for the first
            # time. Matching these two templates does not import dis.
            for fn in tuple(dict.values(scope)):
                if type(fn) is types.FunctionType and fn.__globals__ is scope and fn not in _bound:
                    plan = loop_plan(fn.__code__)
                    if plan in ("filtered_bytes", "grouped_rows"):
                        _bind(fn, automatic=True, plan=plan)


def full(*, module=None):
    profile(threshold=1, module=module)


def stop():
    global _threshold, _scope
    with _binding_lock:
        _threshold = 0
        _scope = None
        if sys.getprofile() is _discover:
            sys.setprofile(None)
        for fn in list(_automatic):
            _unbind(fn)
        _counts.clear()
