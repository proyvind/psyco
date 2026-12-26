"""Check that cancelling the competition runner reaps its isolated worker."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


def worker_exists(pid):
    process = Path(f"/proc/{pid}/stat")
    try:
        return process.read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def main():
    repo = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pid_file = root / "worker.pid"
        script = (
            "import os, time; from pathlib import Path;"
            f"Path({str(pid_file)!r}).write_text(str(os.getpid())); time.sleep(60)"
        )
        config = root / "config.json"
        config.write_text(json.dumps({"controlled": {"command": [sys.executable, "-c", script]}}))
        richards = root / "placeholder.py"
        richards.write_text("# The controlled worker ignores the test harness.\n")
        args = [
            sys.executable, str(repo / "benchmarks/competition/run.py"), str(config),
            "--workspace", str(root / "run"),
            "--richards-source", str(richards),
            "--cpu", str(min(os.sched_getaffinity(0))),
            "--rounds", "1", "--timeout", "45",
        ]
        runner = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pid = None
        try:
            end = time.monotonic() + 8
            while time.monotonic() < end:
                if pid_file.exists() and pid_file.stat().st_size:
                    pid = int(pid_file.read_text())
                    break
                if runner.poll() is not None:
                    raise AssertionError("runner exited before starting its worker")
                time.sleep(0.05)
            assert pid is not None, "controlled worker did not start"
            assert worker_exists(pid), "controlled worker not running before cancellation"
            runner.send_signal(signal.SIGTERM)
            code = runner.wait(timeout=5)
            assert not worker_exists(pid), "cancelled runner left its controlled worker running"
            assert code == 128 + signal.SIGTERM, code
        finally:
            if runner.poll() is None:
                runner.kill()
                runner.wait(timeout=5)
            if pid is not None and worker_exists(pid):
                os.kill(pid, signal.SIGKILL)
    print("ok benchmark cancellation reaped the isolated worker")


if __name__ == "__main__":
    main()
