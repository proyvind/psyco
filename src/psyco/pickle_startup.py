"""Enable or disable automatic pickle routing in this virtual environment."""
import sys
import sysconfig
from pathlib import Path


def main():
    if sys.argv[1:] not in (["enable"], ["disable"]):
        raise SystemExit("usage: python -m psyco.pickle_startup enable|disable")
    if sys.prefix == sys.base_prefix:
        raise SystemExit("Run inside a dedicated virtual environment.")
    prefix = Path(sys.prefix).resolve()
    directory = Path(sysconfig.get_path("purelib")).resolve()
    if prefix not in directory.parents:
        raise SystemExit("The target site-packages is outside this environment.")
    path = directory / "psyco3_pickle.pth"
    line = b"import psyco\n"
    if path.is_symlink() or (path.exists() and path.read_bytes() != line):
        raise SystemExit("Refusing to overwrite an unrelated startup file.")
    if sys.argv[1] == "disable":
        path.unlink(missing_ok=True)
    elif not path.exists():
        with path.open("xb") as stream:
            stream.write(line)
    print(path)


if __name__ == "__main__":
    main()
