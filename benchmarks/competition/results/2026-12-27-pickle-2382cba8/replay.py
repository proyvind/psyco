"""Rebuild all paired statistics from the trusted PR 52 archive with CPython 3.12."""
import json, gzip, tempfile, sys, subprocess
from pathlib import Path
here = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    for part in sorted(here.glob("raw*.json.gz")):
        for name, text in json.loads(gzip.decompress(part.read_bytes())).items():
            path = (root / "next" / name).resolve()
            if not path.is_relative_to(root / "next"):
                raise ValueError(name)
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("x") as stream:
                stream.write(text)
    subprocess.run([sys.executable, str(here / "report.py"), "next"], cwd=root, check=True)
    for name in ["paired.csv", "timings.csv", "geomeans.csv"]:
        if (root / name).read_bytes() != gzip.decompress((here / (name + ".gz")).read_bytes()):
            raise ValueError(name)
        print(name, "verified")
