"""CPython pickle API with bounded, native list specializations.

Importing this module installs the two trampolines. Call uninstall() to
restore the previous functions. Never unpickle data from untrusted sources.
"""
import pickle as _stdlib
from pickle import *

# CPython supports running with the C accelerator absent or disabled.
# Do not undo that choice or import the extension in a pure Python process.
if _stdlib.Pickler is _stdlib._Pickler:
    _native = None
else:
    import _pickle as _native
    from ._pickle_fast import dumps, loads

__all__ = _stdlib.__all__


def __getattr__(name):
    return getattr(_stdlib, name)


def install():
    """Replace only unmodified CPython entry points, preserving other hooks."""
    if _native is None:
        return
    for name in ("dumps", "loads"):
        if getattr(_stdlib, name) is getattr(_native, name):
            # Pickled references must resolve on machines without Psyco.
            globals()[name].__module__ = "pickle"
            setattr(_stdlib, name, globals()[name])


def uninstall():
    """Restore the two originals if these trampolines still own them."""
    if _native is None:
        return
    for name in ("dumps", "loads"):
        if getattr(_stdlib, name) is globals()[name]:
            setattr(_stdlib, name, getattr(_native, name))


install()
