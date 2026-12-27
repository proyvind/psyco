"""CPython pickle API with bounded, native list specializations.

Importing this module installs the two trampolines. Call uninstall() to
restore the previous functions. Never unpickle data from untrusted sources.
"""
import pickle as _stdlib
from pickle import *

# CPython supports running with the C accelerator absent or disabled.
# Do not undo that choice or import the extension in a pure Python process.
if _stdlib.Pickler is _stdlib._Pickler:
    _routes = ()
else:
    import _pickle as _native
    from ._pickle_fast import dumps, loads

    # Keep the same originals for the entire lifetime of each trampoline.
    # Other packages can rebind _pickle or the public aliases at any time.
    _routes = (("dumps", _native.dumps, dumps), ("loads", _native.loads, loads))

__all__ = _stdlib.__all__


def __getattr__(name):
    return getattr(_stdlib, name)


def install():
    """Replace only unmodified CPython entry points, preserving other hooks."""
    for name, original, replacement in _routes:
        if getattr(_stdlib, name) is original:
            # Pickled references must resolve on machines without Psyco.
            replacement.__module__ = "pickle"
            setattr(_stdlib, name, replacement)


def uninstall():
    """Restore the two originals if these trampolines still own them."""
    for name, original, replacement in _routes:
        if getattr(_stdlib, name) is replacement:
            setattr(_stdlib, name, original)


install()
