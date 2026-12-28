"""Rebuild the CSV summaries from each raw ledger without the original runners."""
import gzip
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

here = Path(__file__).resolve().parent
index = json.loads((here / "replay-index.json").read_text())
assert set(index) == {p.name for p in here.glob("*.csv")}
with TemporaryDirectory() as td:
    root = Path(td)
    archives = {p.name.removesuffix("-raw.json.gz"): p for p in sorted(here.glob("*-raw.json.gz"))}
    for stage, archive in archives.items():
        folder = root / stage
        folder.mkdir()
        for name, content in json.loads(gzip.decompress(archive.read_bytes())).items():
            path = (folder / name).resolve()
            if not path.is_relative_to(folder):
                raise ValueError(name)
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("x") as stream:
                stream.write(content)
        subprocess.run([sys.executable, str(here / "summarize.py"), str(folder)],check=True)
        for archive_name, (owner, basename) in index.items():
            if owner != stage:
                continue
            actual = folder / basename
            if actual.read_bytes() != (here / archive_name).read_bytes():
                raise ValueError(archive_name)
        print(stage, "verified")
    assert {owner for owner, _ in index.values()} <= set(archives)
