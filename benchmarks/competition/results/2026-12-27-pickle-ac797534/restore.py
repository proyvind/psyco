"""Unpack a trusted report and verify the summary tables using Python 3.12."""
import sys,gzip,json,subprocess,tempfile
from pathlib import Path
def unpack(f):
    return json.loads(gzip.decompress(f.read_bytes()))
folder=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as temp:
    base=Path(temp)
    for f in sorted(folder.glob('*.json.gz')):
        for name,data in unpack(f).items():
            dest=(base/name).resolve()
            assert dest.is_relative_to(base) and not dest.exists()
            dest.parent.mkdir(parents=True,exist_ok=True)
            if f.name=='scripts.json.gz':
                dest.write_text(data)
            elif name.endswith('.jsonl'):
                dest.write_text(''.join(json.dumps(x)+'\n' for x in data))
            else:
                dest.write_text(json.dumps(data))
    subprocess.run([sys.executable,'report.py','.','initial','hash'],cwd=base,check=True)
    for name in ('timings.csv','paired.csv','geomeans.csv'):
        expected=(folder/name).read_bytes() if (folder/name).exists() else gzip.decompress((folder/(name+'.gz')).read_bytes())
        assert (base/name).read_bytes()==expected,name
        print(name,'OK')
