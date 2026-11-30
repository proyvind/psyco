"""Choose the native extension for the CPython ABI that will load it."""

import sys
import sysconfig
from pathlib import Path

from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext


class BuildExt(build_ext):
    def build_extensions(self):
        if sys.platform != "linux" or sys.implementation.name != "cpython":
            raise RuntimeError("Psyco requires CPython on Linux")
        super().build_extensions()


frame_backend = sys.version_info[:2] == (3, 15) and not sysconfig.get_config_var(
    "Py_GIL_DISABLED"
)
source = "c/py3/module.c" if frame_backend else "c/py3/public.c"
headers = sorted(str(path) for path in Path("c/py3").glob("*.h"))
compile_args = ["-std=gnu11"]
machine = sysconfig.get_platform().split("-")[-1]
if machine.startswith("arm") and machine != "arm64":
    compile_args.append("-marm")

setup(
    ext_modules=[
        Extension(
            "psyco._psyco",
            [source],
            depends=headers + ["c/ivm/asm-fragment.h"],
            extra_compile_args=compile_args,
        )
    ],
    cmdclass={"build_ext": BuildExt},
)
