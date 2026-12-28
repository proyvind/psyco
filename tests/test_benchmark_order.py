"""Check that shuffling workloads does not defeat engine counterbalancing."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
import io
import json
from pathlib import Path
import statistics
import sys
import unittest
from unittest.mock import patch


driver = Path(__file__).resolve().parents[1] / "benchmarks" / "automatic.py"
spec = spec_from_file_location("automatic", driver)
automatic = module_from_spec(spec)
spec.loader.exec_module(automatic)


class BenchmarkOrderTests(unittest.TestCase):
    def test_each_workload_rotates_independently(self):
        for engines in (["python", "psyco"], ["python", "psyco", "scoped"]):
            with self.subTest(engines=engines):
                self.check_order(engines)

    def check_order(self, engines):
        workloads = ["richards", "deltablue"]
        commands = []

        def run(cmd, **kwargs):
            _, engine, name, output = cmd[-4:]
            # An equal engine always costs its position within the batch.
            position = len(commands) % len(engines) + 1
            commands.append((name, engine))
            Path(output).write_text(json.dumps({
                "benchmarks": [{"runs": [{"values": [position] * 3}]}],
            }))

        output = io.StringIO()
        argv = [str(driver), "--cpu", "0", "--processes", str(2 * len(engines)),
                "--bench", *workloads, "--engine", *engines]
        with patch.object(sys, "argv", argv), patch.object(automatic.os, "sched_setaffinity", create=True), \
                patch.object(automatic.subprocess, "run", side_effect=run), redirect_stdout(output):
            automatic.main()

        positions = defaultdict(Counter)
        for index, (name, engine) in enumerate(commands):
            positions[name, engine][index % len(engines)] += 1
        values = defaultdict(list)
        for index, line in enumerate(output.getvalue().splitlines()):
            row = json.loads(line)
            self.assertEqual(row["engine_position"], index % len(engines))
            values[row["workload"], row["engine"]].append(row["median"])
        for name in workloads:
            for engine in engines:
                self.assertEqual(positions[name, engine], Counter({i: 2 for i in range(len(engines))}))
                self.assertEqual(statistics.median(values[name, engine]), (len(engines) + 1) / 2)


if __name__ == "__main__":
    unittest.main()
