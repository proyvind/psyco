"""Psyco's specializing compiler for CPython."""

import builtins
from . import _psyco
from ._psyco import cpu_features

if not hasattr(builtins, "__in_psyco__"):
    builtins.__in_psyco__ = False


def _profile_globals(module):
    if module is None or isinstance(module, dict):
        return module
    import sys
    if isinstance(module, str):
        loaded = sys.modules.get(module)
        if loaded is None:
            raise ValueError(f"module {module!r} is not loaded")
        module = loaded
    if isinstance(module, type(sys)):
        return vars(module)
    raise TypeError("expected a loaded module, its name, or a globals dictionary")


def _check_depth(rec):
    if rec is not None and rec != 0:
        raise NotImplementedError(
            "recursive specialization depth is unavailable on Python 3"
        )


if hasattr(_psyco, "_set_compiler"):
    _binding_api = ("bind", "unbind", "proxy", "unproxy", "cannotcompile")
    _frame_api = ("full", "profile", "stop", "error")

    def __getattr__(name):
        if name in _binding_api:
            from . import frame
            globals().update({key: getattr(frame, key) for key in _binding_api})
        elif name in _frame_api:
            from . import _frame_mode
            globals().update({key: getattr(_frame_mode, key) for key in _frame_api})
        else:
            raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
        return globals()[name]

    def __dir__():
        return sorted(set(globals()).union(_binding_api, _frame_api))

    __all__ = [*_binding_api, *_frame_api, "cpu_features"]
else:
    # Importing psyco for feature detection must not load the bytecode compiler
    # and dispatcher. Resolve the public API only when first used, as on the
    # frame backend. The extension and __in_psyco__ marker remain eager.
    _portable_api = ("bind", "unbind", "proxy", "unproxy", "full", "profile",
                     "stop", "cannotcompile", "error")

    def __getattr__(name):
        if name in _portable_api:
            from . import portable_api
            globals().update({key: getattr(portable_api, key) for key in _portable_api})
            return globals()[name]
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    def __dir__():
        return sorted(set(globals()).union(_portable_api))

    __all__ = [*_portable_api, "cpu_features"]
