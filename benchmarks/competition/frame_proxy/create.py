"""Paired creation cost for functions and ordinary bound methods."""
import os, sys, subprocess, json, time, statistics
from pathlib import Path
d = Path(__file__).parent
out = Path(sys.argv[1])
cpu = sys.argv[2]
sites = json.loads((out/'cold-engines.json').read_text())
with (out/('creation-'+cpu+'.jsonl')).open('x') as f:
    for i in range(32):
        order = list(sites)
        start = (i // 2) % len(order)
        order = order[start:] + order[:start]
        for k in (order if i % 2 == 0 else reversed(order)):
            p = subprocess.run(['taskset','-c',cpu,sys.executable,'-S',str(d/'create_probe.py')],
                env=dict(os.environ, PYTHONHASHSEED='1', PYTHONPATH=sites[k]),
                capture_output=True, timeout=8, check=True)
            print(json.dumps(dict(engine=k,round=i+1,samples_ns=json.loads(p.stdout),
                cpu=int(cpu),completed=time.time(),rc=p.returncode)),file=f,flush=True)
