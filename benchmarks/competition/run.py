"""Run a configured matrix with fresh, interleaved processes on one CPU."""
import argparse
from contextlib import suppress
import importlib.metadata
import json
import os
from pathlib import Path
import random
import resource
import signal
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
_termination = 0


def _request_stop(signum, _frame):
    global _termination
    _termination = signum


def install_shutdown_handler():
    signal.signal(signal.SIGTERM, _request_stop)


def _check_shutdown():
    if _termination:
        raise SystemExit(128 + _termination)


def prepare(workspace, source=None):
    if source is None:
        source = importlib.metadata.distribution('pyperformance').locate_file(
            'pyperformance/data-files/benchmarks/bm_richards/run_benchmark.py')
    # Python 2.7 needs print_function to parse the trace helper, even though
    # tracing is disabled. The benchmark algorithm and invariant are unchanged.
    target = workspace / 'richards_source.py'
    contents = 'from __future__ import print_function\n' + source.read_text()
    if target.exists():
        if target.read_text() != contents:
            raise FileExistsError('existing Richards source differs from installed pyperformance')
    else:
        target.write_text(contents)


def execute(command, env, workspace, cpu, timeout):
    _check_shutdown()
    start = time.monotonic()
    usage_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    timed_out = False
    with tempfile.TemporaryFile(mode='w+') as output, tempfile.TemporaryFile(mode='w+') as errors:
        process = subprocess.Popen(['taskset', '-c', str(cpu), *command],
                                   cwd=workspace, env=env, stdout=output,
                                   stderr=errors, start_new_session=True)
        peak = 0
        try:
            while process.poll() is None:
                _check_shutdown()
                if time.monotonic() - start > timeout:
                    timed_out = True
                    break
                try:
                    for line in Path('/proc/%d/status' % process.pid).read_text().splitlines():
                        if line.startswith(('VmRSS:', 'VmHWM:')):
                            peak = max(peak, int(line.split()[1]))
                except (FileNotFoundError, ProcessLookupError):
                    pass
                time.sleep(0.025)
        finally:
            # Until we reap the leader, its PID cannot name another group.
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        _check_shutdown()
        elapsed = time.monotonic() - start
        usage_after = resource.getrusage(resource.RUSAGE_CHILDREN)
        output.seek(0)
        errors.seek(0)
        return dict(rc=process.returncode, stdout=output.read(),
                    stderr=errors.read()[-3000:], wall_seconds=elapsed,
                    sampled_peak_rss_kib=peak, timed_out=timed_out,
                    user_cpu_seconds=usage_after.ru_utime-usage_before.ru_utime,
                    system_cpu_seconds=usage_after.ru_stime-usage_before.ru_stime)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--cpu', type=int, required=True)
    parser.add_argument('--alternate', action='store_true',
                        help='reverse the order of exactly two engines every second round')
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--timeout', type=float, default=100)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--richards-source', type=Path,
                        help='pinned upstream pyperformance run_benchmark.py for offline use')
    args = parser.parse_args()
    if args.rounds < 1 or args.timeout <= 0:
        parser.error('positive rounds and timeout required')
    workspace = args.workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    prepare(workspace, args.richards_source)
    if args.prepare_only:
        return
    engines = json.loads(args.config.read_text())
    if args.alternate and len(engines) != 2:
        parser.error('--alternate requires exactly two engines')
    output = workspace / 'matrix-results.jsonl'
    # Refuse accidental duplicate rounds; a different run takes a new workspace.
    with output.open('x') as ledger:
        for trial in range(args.rounds):
            names = list(engines)
            if args.alternate:
                if trial % 2:
                    names.reverse()
            else:
                random.Random(20261226 + trial).shuffle(names)
            for name in names:
                cfg = engines[name]
                env = dict(os.environ, PYTHONHASHSEED='1', PYTHON_JIT=str(cfg.get('jit', 0)),
                           OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1',
                           NUMBA_NUM_THREADS='1', PSYCO_BENCHMARK_WORKSPACE=str(workspace))
                env.pop('PYTHONPATH', None)
                if cfg.get('pythonpath'):
                    env['PYTHONPATH'] = cfg['pythonpath']
                command = cfg['command']
                try:
                    measured = execute([*command, str(HERE / 'worker.py'), cfg.get('mode', 'plain')],
                                       env, workspace, args.cpu, args.timeout)
                    row = dict(engine=name, round=trial + 1, elapsed_seconds=measured['wall_seconds'],
                               sampled_peak_rss_kib=measured['sampled_peak_rss_kib'], rc=measured['rc'],
                               stderr=measured['stderr'], timed_out=measured['timed_out'],
                               user_cpu_seconds=measured['user_cpu_seconds'],
                               system_cpu_seconds=measured['system_cpu_seconds'])
                    if measured['rc'] == 0:
                        try:
                            row['results'] = json.loads(measured['stdout'])
                        except ValueError:
                            row['error'] = measured['stdout'][-3000:]
                    else:
                        row['error'] = measured['stderr']
                    start = time.monotonic()
                    try:
                        cold = subprocess.run(['taskset', '-c', str(args.cpu), *command,
                                               '-c', 'print(42)'], env=env, cwd=workspace,
                                              capture_output=True, timeout=35)
                        row['startup_seconds'] = (time.monotonic() - start
                                                  if cold.returncode == 0 and cold.stdout.strip() == b'42'
                                                  else None)
                    except subprocess.TimeoutExpired:
                        row['startup_seconds'] = None
                    _check_shutdown()
                except OSError as exc:
                    row = dict(engine=name, round=trial + 1, error=str(exc))
                ledger.write(json.dumps(row) + '\n')
                ledger.flush()
                print('%d %s %s' % (trial + 1, name, 'OK' if 'results' in row else 'FAIL'), flush=True)


if __name__ == '__main__':
    install_shutdown_handler()
    main()
