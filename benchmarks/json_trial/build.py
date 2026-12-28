"""Build the isolated experiment and run differential checks."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import sysconfig

if not __debug__ or os.getenv("PYTHONOPTIMIZE"):
    raise RuntimeError("checks require assertions")
os.chdir(Path(__file__).resolve().parent)
compiler = shlex.split(os.environ.get("CC", "gcc"))
if shutil.which("ccache"):
    compiler.insert(0, "ccache")
subprocess.run(compiler + ["-O3", "-fPIC", "-c", "-I" + sysconfig.get_path("include"),
                           "trial.c", "-o", "trial.o"], check=True)
subprocess.run(compiler + ["-shared", "trial.o", "-o",
                           "_sparse" + sysconfig.get_config_var("EXT_SUFFIX")], check=True)
subprocess.run([sys.executable, "check_trial.py"], check=True)
