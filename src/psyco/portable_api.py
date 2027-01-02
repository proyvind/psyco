"""Function-call adapter for CPython builds without the 3.15 frame backend."""

import sys
import types
import weakref
from _thread import RLock

from . import _check_depth, _profile_globals, _psyco
from ._loops import loop_plan
from ._support import _UNSUPPORTED_CODE_FLAGS, copy_function, functions


class error(Exception):
    pass


_originals = weakref.WeakKeyDictionary()
_bound = weakref.WeakKeyDictionary()
_counts = weakref.WeakKeyDictionary()
# Code objects compare by value. Index by identity and verify weak hits
# because a dead code object's address can be reused before cleanup.
_disabled = {}
_disabled_lock = RLock()


_automatic = weakref.WeakSet()
_threshold = 0
_INACTIVE = object()  # A saved profile hook must not probe globals after stop().
_scope = _INACTIVE
_binding_lock = RLock()


def _disable_code(code):
    key = id(code)

    def discard(ref):
        with _disabled_lock:
            if _disabled.get(key) is ref:
                del _disabled[key]

    with _disabled_lock:
        _disabled[key] = weakref.ref(code, discard)


def _is_disabled(code):
    ref = _disabled.get(id(code))
    return ref is not None and ref() is code


def _monitored(code):
    if sys.gettrace() is not None:
        return True
    profiler = sys.getprofile()
    if profiler is not None and profiler is not _discover:
        return True
    monitoring = getattr(sys, "monitoring", None)
    if monitoring is not None:
        # Probe all public tool IDs on each call. An empty name is valid.
        tool = monitoring.get_tool
        if tool(0) is not None and (
            monitoring.get_events(0) or monitoring.get_local_events(0, code)
        ):
            return True
        if tool(1) is not None and (
            monitoring.get_events(1) or monitoring.get_local_events(1, code)
        ):
            return True
        if tool(2) is not None and (
            monitoring.get_events(2) or monitoring.get_local_events(2, code)
        ):
            return True
        if tool(3) is not None and (
            monitoring.get_events(3) or monitoring.get_local_events(3, code)
        ):
            return True
        if tool(4) is not None and (
            monitoring.get_events(4) or monitoring.get_local_events(4, code)
        ):
            return True
        if tool(5) is not None and (
            monitoring.get_events(5) or monitoring.get_local_events(5, code)
        ):
            return True
    return False


# Match the whole global read except the trailing RETURN_VALUE. Include
# interpreter-specific caches (notably the RESUME cache on 3.15).
_GLOBAL_PREFIX = (lambda: __in_psyco__).__code__.co_code[:-2]


def _specialize(fn, plan=None):
    code = fn.__code__
    if _disabled and _is_disabled(code):
        return None
    if plan is None:
        plan = loop_plan(code)
    if plan is None:
        # Generic lowering only accepts the marker as a global. Whole-loop
        # templates above may legitimately use other names.
        if (code.co_names and code.co_names[0] != "__in_psyco__"
                and code.co_code.startswith(_GLOBAL_PREFIX)):
            return None
        from .compiler import lower
        plan = lower(code)
    if plan is None:
        return None
    compiled = _psyco._compile(code, plan)
    if compiled is not None and plan == "grouped_rows":
        import functools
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
    # Private to this dispatcher. Never cache call values or defaults.
    keyword_index = {names[i]: i for i in range(positional_only, nparams)}
    # Complete calls need no defaults. Other shapes keep dynamic binding.
    full_plan = (type(compiled) is getattr(_psyco, "_Compiled", None)
                 and byte_arg is None and nparams <= 16)
    # Cache the binding shape only. Defaults can change between calls.
    single_kwonly = nparams == positional + 1
    pair_kwonly = code.co_kwonlyargcount == 2
    partial_plan = (getattr(compiled, "_with_defaults", None)
                    if full_plan and positional == nparams else None)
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
            _is_disabled(code)
            or (target is not None and _is_disabled(target.__code__))
        ):
            return original(*args, **kwargs)
        if not _monitored(code) and len(args) <= positional:
            params = args
            if kwargs or len(args) != nparams:
                if (
                    not kwargs and positional == nparams and len(args) + 1 == positional
                ):
                    # Read a single snapshot even if defaults change on another thread.
                    defaults = original.__defaults__
                    if type(defaults) is not tuple or not defaults:
                        return original(*args)
                    params = args + (defaults[-1],)
                elif not kwargs and positional == nparams:
                    # Positional defaults align with the rightmost parameters.
                    needed = positional - len(args)
                    defaults = original.__defaults__
                    if type(defaults) is not tuple or len(defaults) < needed:
                        return original(*args)
                    params = args + defaults[-needed:]
                elif (
                    len(kwargs) == 1 and len(args) + 1 == nparams
                    and positional_only < nparams
                    and next(iter(kwargs)) is names[-1]
                ):
                    # Literal keywords normally share the parameter name object.
                    params = args + (kwargs[names[-1]],)
                elif full_plan and len(args) + len(kwargs) == nparams:
                    answer = compiled(*args, **kwargs)
                    if answer is not NotImplemented:
                        return answer
                    return original(*args, **kwargs)
                elif partial_plan is not None:
                    answer = partial_plan(original.__defaults__, *args, **kwargs)
                    if answer is not NotImplemented:
                        return answer
                    return original(*args, **kwargs)
                elif single_kwonly and not kwargs and len(args) == positional:
                    kwdefaults = original.__kwdefaults__
                    if kwdefaults is None:
                        return original(*args)
                    value = dict.get(kwdefaults, names[-1], missing)
                    if value is missing:
                        return original(*args)
                    params = args + (value,)
                elif pair_kwonly and not kwargs and len(args) == positional:
                    kwdefaults = original.__kwdefaults__
                    if kwdefaults is None:
                        return original(*args)
                    first_value = dict.get(kwdefaults, names[-2], missing)
                    if first_value is missing:
                        return original(*args)
                    second_value = dict.get(kwdefaults, names[-1], missing)
                    if second_value is missing:
                        return original(*args)
                    params = args + (first_value, second_value)
                else:
                    start = len(args)
                    values = [missing] * nparams
                    if start:
                        values[:start] = args
                    for key, value in kwargs.items():
                        if type(key) is not str:
                            return original(*args, **kwargs)
                        i = keyword_index.get(key)
                        if i is None or i < start or values[i] is not missing:
                            return original(*args, **kwargs)
                        values[i] = value
                    # Every accepted keyword fills a distinct empty slot.
                    if start + len(kwargs) < nparams:
                        defaults = original.__defaults__
                        first = (
                            positional
                            if defaults is None
                            else positional - tuple.__len__(defaults)
                        )
                        kwdefaults = original.__kwdefaults__
                        for i in range(start, nparams):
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
    import functools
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
    # Keep the attempted marker after explicit unbind. A restored original
    # must still reach stale binding cleanup while the trampoline is bound.
    previous = _counts.get(fn)
    if previous is not None and previous[1] == -2:
        _counts[fn] = (previous[0], -1)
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
            _disable_code(obj)
            return
        for fn in functions(obj):
            pair = _bound.get(fn)
            code = pair[0].__code__ if pair and fn.__code__ is pair[1] else fn.__code__
            _disable_code(code)
            _unbind(fn)


def _discover_python(frame, event, arg):
    if event != "call" or not _threshold:
        return
    scope = _scope
    namespace = frame.f_globals
    if scope is not None and namespace is not scope:
        return
    code = frame.f_code
    # Neither loop plans nor lowering support variadic or suspended code.
    # Skip namespace lookup and locking, including on generator resumes.
    if code.co_flags & _UNSUPPORTED_CODE_FLAGS:
        return
    fn = dict.get(namespace, code.co_name)
    if fn is None:  # Most methods have no matching module global.
        return
    if type(fn) is types.FunctionType:
        _discover_target(namespace, code, fn)


def _discover_target(namespace, code, fn):
    if fn.__code__ is not code:
        return
    # Code can be shared by functions created in distinct namespaces.
    if fn.__globals__ is not namespace:
        return
    with _binding_lock:
        if not _threshold or fn.__code__ is not code or (_scope is not None and fn.__globals__ is not _scope):
            return
        entry = _counts.get(fn)
        if entry is not None and entry[1] == -2 and entry[0]() is code:
            return
        pair = _bound.get(fn)
        if pair:
            if code is pair[1]:
                return
            _unbind(fn)
            _counts.pop(fn, None)
            entry = None
        # Both the warmup count and a failed specialization belong to
        # this exact code object. Do not retain replaced code or its constants.
        if entry is None or entry[0]() is not code:
            code_ref, hits = weakref.ref(code), 0
        else:
            code_ref, hits = entry
            if hits < 0:
                return
        module = fn.__module__
        if type(module) is str and (module == "psyco" or module.startswith("psyco.")):
            return
        hits += 1
        if hits < _threshold:
            _counts[fn] = (code_ref, hits)
        else:
            # -2 skips the binding lookup until a successful bind or code change.
            _counts[fn] = (code_ref, -2)
            _bind(fn, automatic=True)


_discover = None


def profile(*, threshold=8, module=None):
    global _threshold, _scope, _discover
    if type(threshold) is not int or threshold < 1:
        raise ValueError("expected a positive threshold")
    profiler = sys.getprofile()
    if profiler is not None and profiler is not _discover:
        raise error("another profiler is active")
    scope = _profile_globals(module)
    with _binding_lock:
        if _discover is None:
            factory = getattr(_psyco, "_scoped_filter", None)
            _discover = factory(_discover_target) if factory else _discover_python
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
        _scope = _INACTIVE
        if _discover is not None and sys.getprofile() is _discover:
            sys.setprofile(None)
        for fn in list(_automatic):
            _unbind(fn)
        _counts.clear()
