import statistics,json
from collections import defaultdict
d=defaultdict(dict)
for i in range(3):
    for line in open(f'final{i}.jsonl'):
        r=json.loads(line)
        d[r['case']].setdefault(r['engine']+'_'+r['op'],[]).append(r['median'])
print('case,'+','.join(next(iter(d.values()))))
for k,row in d.items():
    assert len(row)==9 and all(len(v)==3 for v in row.values())
    print(k+','+','.join(str(round(statistics.median(v),3)) for v in row.values()))
