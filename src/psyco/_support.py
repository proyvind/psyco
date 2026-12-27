"""Function handling shared by the two CPython adapters."""

import types

from . import _psyco

# CO_VARARGS, CO_VARKEYWORDS, CO_GENERATOR, CO_COROUTINE and CO_ASYNC_GENERATOR.
_UNSUPPORTED_CODE_FLAGS = 0x04 | 0x08 | 0x20 | 0x80 | 0x200


def functions(obj):
    if isinstance(obj, types.MethodType):
        obj = obj.__func__
    if isinstance(obj, types.FunctionType):
        return (obj,)
    if isinstance(obj, (type, types.ModuleType)):
        result = []
        for fn in vars(obj).values():
            if isinstance(fn, (classmethod, staticmethod)):
                fn = fn.__func__
            if isinstance(fn, types.FunctionType):
                result.append(fn)
        return result
    raise TypeError("expected a Python function, method, module or class")


def copy_function(fn, code):
    args = (code, fn.__globals__, fn.__name__, fn.__defaults__, fn.__closure__)
    copy = _psyco._copy_function(args, fn.__builtins__)
    copy.__kwdefaults__ = fn.__kwdefaults__
    copy.__qualname__ = fn.__qualname__
    return copy
