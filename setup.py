"""Build the Psyco backend for the running interpreter."""

import os
import sys

if sys.version_info[0] == 2:
    execfile(os.path.join(os.path.dirname(__file__), "setup_legacy.py"))
else:
    try:
        from setuptools import Extension, setup
    except ImportError:
        from distutils.core import Extension, setup
    from platform import python_implementation

    if python_implementation() != "CPython" or sys.version_info[:2] > (3, 15):
        raise RuntimeError("The Python 3 backend requires CPython 3.0 through 3.15")
    if not sys.platform.startswith("linux"):
        raise RuntimeError("The Python 3 backend targets Linux")
    modern = sys.version_info[:2] == (3, 15) and not getattr(
        sys, "abiflags", ""
    ).endswith("t")
    source = "module.c" if modern else "public.c"
    options = ["-std=gnu11"]
    if os.uname()[4].startswith("arm"):
        options.append("-marm")
    setup(
        name="psyco",
        version="1.7.0a1",
        packages=["psyco"],
        package_dir={"psyco": "python3/psyco"},
        ext_modules=[
            Extension(
                "psyco._psyco",
                ["c/py3/" + source],
                depends=[
                    "c/py3/" + f
                    for f in (
                        "native.h",
                        "asm.h",
                        "cpu.h",
                        "portable.h",
                        "portable-asm.h",
                        "compat.h",
                    )
                ]
                + ["c/ivm/asm-fragment.h"],
                extra_compile_args=options,
            )
        ],
    )
