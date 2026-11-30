"""Psyco's specializing compiler for CPython."""

import builtins
from . import _psyco
from ._psyco import cpu_features

if not hasattr(builtins, "__in_psyco__"):
    builtins.__in_psyco__ = False


def _check_depth(rec):
    if rec is not None and rec != 0:
        raise NotImplementedError(
            "recursive specialization depth is unavailable on Python 3"
        )


if hasattr(_psyco, "_set_compiler"):
    from .frame import (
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
