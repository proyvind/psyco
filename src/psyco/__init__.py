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
    _mode_api = ("full", "profile", "stop", "error")

    def __getattr__(name):
        if name in _binding_api:
            from . import frame
            globals().update({key: getattr(frame, key) for key in _binding_api})
        elif name in _mode_api:
            from . import _frame_mode
            globals().update({key: getattr(_frame_mode, key) for key in _mode_api})
        else:
            raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
        return globals()[name]

    def __dir__():
        return sorted(set(globals()).union(_binding_api, _mode_api))

    __all__ = [*_binding_api, *_mode_api, "cpu_features"]
else:
    from .portable_api import (
        bind,
        unbind,
        proxy,
        unproxy,
        full,
        profile,
        stop,
        cannotcompile,
        error,
    )


# Defer the loader and all pickle imports until pickle is actually requested.
def _install_pickle_hook():
    import sys
    if "pickle" in sys.modules:
        module = sys.modules["pickle"]
        if (module is not None and hasattr(module, "dumps") and
                hasattr(module, "loads") and hasattr(module, "__all__")):
            from . import pickle
        return
    from _frozen_importlib_external import PathFinder
    if PathFinder not in sys.meta_path or globals().get("_pickle_finder") in sys.meta_path:
        return

    class Finder:
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "pickle":
                from ._pickle_hook import find_pickle
                return find_pickle(self, path, target)

    global _pickle_finder
    _pickle_finder = Finder()
    sys.meta_path.insert(sys.meta_path.index(PathFinder), _pickle_finder)


_install_pickle_hook()
del _install_pickle_hook
