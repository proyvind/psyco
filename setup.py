"""Choose the native extension for the CPython ABI that will load it."""

import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext


class BuildExt(build_ext):
    def build_extensions(self):
        if sys.platform != "linux" or sys.implementation.name != "cpython":
            raise RuntimeError("Psyco requires CPython on Linux")
        mode = os.environ.get("PSYCO_PGO", "auto")
        if mode not in {"auto", "0", "1"}:
            raise RuntimeError("PSYCO_PGO must be auto, 0 or 1")
        if mode == "0" or (mode == "auto" and not frame_backend):
            return self.build_unprofiled()

        # Only run an instrumented binary when the compiler targets this
        # interpreter. Other targets continue to use the ordinary build.
        native = sysconfig.get_platform() == self.plat_name and not os.environ.get("_PYTHON_HOST_PLATFORM")
        macros = ""
        if frame_backend and native and self.compiler.compiler_type == "unix":
            command = [*self.compiler.compiler_so, "-dM", "-E", "-x", "c", "-"]
            result = subprocess.run(command, input="", text=True, capture_output=True)
            if result.returncode == 0:
                macros = result.stdout
        machine = os.uname().machine
        target_macro = {"x86_64": "__x86_64__", "aarch64": "__aarch64__"}.get(machine)
        supported = (
            target_macro is not None
            and f"#define {target_macro} 1" in macros
            and "#define __LP64__ 1" in macros
            and "#define __GNUC__ " in macros
            and "#define __clang__ " not in macros
        )
        if supported:
            gcc_major = next(int(line.split()[-1]) for line in macros.splitlines()
                             if line.startswith("#define __GNUC__ "))
            self.build_profiled(gcc_major)
        elif mode == "1":
            raise RuntimeError("PSYCO_PGO=1 requires native GCC on x86-64 or AArch64 with CPython 3.15 GIL")
        else:
            self.build_unprofiled()

    def build_unprofiled(self):
        if not frame_backend:
            return super().build_extensions()
        # Distutils checks source timestamps, not compiler flags. A frame
        # extension in this directory may have been built with PGO.
        force, compiler_force = self.force, self.compiler.force
        try:
            self.force = self.compiler.force = True
            super().build_extensions()
        finally:
            self.force, self.compiler.force = force, compiler_force

    def build_profiled(self, gcc_major):
        root = Path(__file__).resolve().parent
        extension = self.extensions[0]
        compile_args = extension.extra_compile_args
        link_args = extension.extra_link_args
        lib, temp = self.build_lib, self.build_temp
        force, compiler_force = self.force, self.compiler.force
        with tempfile.TemporaryDirectory(prefix="psyco-pgo-") as scratch:
            try:
                stage = Path(scratch) / "stage"
                self.build_lib = str(stage)
                self.build_temp = str(Path(scratch) / "objects")
                self.force = self.compiler.force = True
                extension.extra_compile_args = [*compile_args, "-fprofile-generate"]
                extension.extra_link_args = [*link_args, "-fprofile-generate"]
                super().build_extensions()
                for path in (root / "src" / "psyco").glob("*.py"):
                    shutil.copy2(path, stage / "psyco" / path.name)
                # Isolated subprocesses import the instrumented build throughout,
                # including from tests that create additional interpreters.
                run = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); "
                       "runpy.run_path(sys.argv[2], run_name='__main__')")
                for script in ("tests/test_port.py", "tools/pgo_train.py"):
                    subprocess.run([sys.executable, "-I", "-S", "-c", run, str(stage),
                                    str(root / script)], check=True)
                # Exercise narrower tiers on a wide build host too. Keep the
                # import path isolated, but allow the width ceiling through.
                env = {key: value for key, value in os.environ.items()
                       if not key.startswith("PYTHON") and key != "PSYCO_SIMD_MAX_BITS"}
                train = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); "
                         "runpy.run_path(sys.argv[2])['train_reductions']()")
                for cap in ("0", "128", "256", None):
                    run_env = env if cap is None else dict(env, PSYCO_SIMD_MAX_BITS=cap)
                    subprocess.run([sys.executable, "-P", "-S", "-c", train, str(stage),
                                    str(root / "tools/pgo_train.py")], env=run_env, check=True)
                self.build_lib = lib
                extension.extra_compile_args = [*compile_args, "-fprofile-use", "-fprofile-correction",
                                                "-Werror=missing-profile"]
                if gcc_major >= 11:
                    extension.extra_compile_args.append("-fprofile-partial-training")
                extension.extra_link_args = link_args
                super().build_extensions()
            finally:
                self.build_lib, self.build_temp = lib, temp
                self.force, self.compiler.force = force, compiler_force
                extension.extra_compile_args, extension.extra_link_args = compile_args, link_args


frame_backend = sys.version_info[:2] == (3, 15) and not sysconfig.get_config_var(
    "Py_GIL_DISABLED"
)
source = "c/py3/module.c" if frame_backend else "c/py3/public.c"
headers = sorted(str(path) for path in Path("c/py3").glob("*.h"))
compile_args = ["-std=gnu11", "-pthread"]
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
            extra_link_args=["-pthread"],
        ),
        Extension("psyco._pickle_fast", ["c/py3/pickle_fast.c"],
                  depends=["c/py3/pickle-graph.h", "c/ivm/asm-fragment.h"],
                  extra_compile_args=compile_args),
    ],
    cmdclass={"build_ext": BuildExt},
)
