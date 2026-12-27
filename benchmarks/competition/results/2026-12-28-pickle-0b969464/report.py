"""Build summary tables from JSONL observations. Input time units documented in README."""
from pathlib import Path
from collections import defaultdict
import json,math,csv,statistics as st,sys,glob,gzip
med=st.median
bins=defaultdict(dict)
paired=[]
def put(stage,group,case,metric,engine,values,scale=1):
    assert values
    bins[stage,group,case,metric][engine]=[v*scale for v in values]
def pair(stage,group,case,metric,engines,values,scale=1):
    for e,col in zip(engines,zip(*values)):
        put(stage,group,case,metric,e,col,scale)
    for idx,e in enumerate(engines):
        if idx==1:continue
        ratios=[row[idx]/row[1] for row in values]
        n=len(ratios);w=sum(r>1 for r in ratios)
        effective=n-ratios.count(1.0)
        tail=min(w,effective-w)
        p=min(1,2*sum(math.comb(effective,k) for k in range(tail+1))/2**effective)
        paired.append([stage,group,case,metric,e,n,w,med(ratios),p])
def rows(f):
    return [json.loads(x) for x in open(f)]
labels={'Integrated devel PGO':'base','Tested PGO':'tested','CPython 3.15':'CPython'}
for root in map(Path,sys.argv[1:]):
 for phase in ['isolate','oneway','single','keys','all','ready','reverse','clean','control','post','trial','wide','guarded','integrated']:
    stage=(root.name or 'a58')+'-'+phase
    p=root/(phase+'-results')
    if not p.exists():continue
    if stage=='a58-ready' and (root/'cold-runtime.jsonl').exists():
        launches=rows(root/'cold-runtime.jsonl')
        for e in sorted({r['engine'] for r in launches}):
            for metric in ('cold_seconds','cpu_seconds','peak_kib'):
                put(stage,'runtime-start','print42',metric,e,[r[metric] for r in launches if r['engine']==e])
    for v in rows(p/'alloc.jsonl') if (p/'alloc.jsonl').exists() else []:
        for field in ('live_bytes','traced_live_blocks','peak_bytes','process_peak_kib'):
            put(stage,'allocation',v['case'],v['op']+'_'+field,'tested' if v['engine']=='psyco' else v['engine'],[v[field]])
    for fn in ('checks','recheck','repeated','reversed','startup','restart','followup','extended','tails','pool','full'):
        if fn=='full' and not list(p.glob('full-*.jsonl')):continue
        f=p/(fn+'.jsonl')
        if not f.exists() and fn!='full':continue
        d=defaultdict(list)
        entries=rows(f) if fn!='full' else [r for ff in sorted(p.glob('full-*.jsonl')) for r in rows(ff)]
        for v in entries:
            if v.get('rc')!=0 or ('workload' in v and 'median_seconds' not in v):
                continue
            k=(v.get('workload',v.get('phase')),labels.get(v['engine'],v['engine']))
            d[k,'wall_us'].append(v.get('median_seconds',v['wall_seconds']))
            if 'sampled_peak_rss_kib' in v:
                putkey=(k,'sampled_peak_rss_kib')
                d[putkey].append(v['sampled_peak_rss_kib']/1e6)
                d[k,'process_cpu_us'].append(v['user_cpu_seconds']+v['system_cpu_seconds'])
            if 'internal_seconds' in v:d[k,'inside_us'].append(v['internal_seconds'])
        for ((k,e),metric),vals in d.items():put(stage,fn,k,metric,e,vals,1e6)
        for ((k,e),metric),vals in list(d.items()):
            if e!='tested':continue
            args=['base','tested','CPython']
            use=[d.get(((k,a),metric)) for a in args]
            if not use[2]:use.pop();args.pop()
            if all(use) and len(set(map(len,use)))==1:pair(stage,fn,k,metric,args,list(zip(*use)),1e6)
    for fn in ('general','thread','focus'):
        if not (p/(fn+'.jsonl')).exists():continue
        data=defaultdict(list)
        for row in rows(p/(fn+'.jsonl')):
            if 'results' not in row or row.get('rc',0):continue
            name=row['engine']
            engine=labels.get(name,name)
            cat='compiler' if name in ('Numba','Nuitka','Cython') else fn
            for what in ['startup_seconds','elapsed_seconds','wall_seconds','sampled_peak_rss_kib','user_cpu_seconds','system_cpu_seconds']:
                if row.get(what) is not None:data[cat,'process',what,engine].append(row[what])
            for case,x in row['results']['data'].items():
                data[cat,case,'first_us',engine].append(x['first_seconds']*1e6)
                data[cat,case,'steady_us',engine].append(med(x['samples_seconds'])*1e6)
                warm=x['warmup_seconds']
                seconds=sum(warm)*x['repeats'] if isinstance(warm,list) else warm
                data[cat,case,'warmup_us',engine].append(seconds*1e6)
        for (cat,case,what,engine),values in data.items():
            put(stage,cat,case,what,engine,values)
            if cat=='general' and engine=='tested' and case!='process':
                put(stage,'compiler',case,what,engine,values)
    if (p/'first-cpu.jsonl').exists():
        cold=defaultdict(dict)
        for v in rows(p/'first-cpu.jsonl'):
            cold[v['round']][labels[v['engine']]]=v
        for m in ('cpu_ns','inside_ns','wall_ns'):
            series=[[r[a][m]for a in ('base','tested')]for r in cold.values() if len(r)==2]
            if series:pair(stage,'startup-balanced','first',m,['base','tested'],series)
    if (p/'first.jsonl').exists():
        for v in rows(p/'first.jsonl'):
            for i,m in enumerate(['first','group']):
                if i and v['mode']!='changing':continue
                pair(stage,'switch',v['mode'],v['op']+'_'+m+'_ns',['base','tested'],[[a[i],b[i]] for a,b in v['samples']])
    if (p/'bursts.jsonl').exists():
        for v in rows(p/'bursts.jsonl'):
            for i,m in enumerate(['first','group']):
                pair(stage,'burst','changing',v['op']+'_'+m+'_ns',['base','tested'],[[med(x[i] for x in a),med(x[i] for x in b)] for a,b in v['samples']])
    if (p/'rich.jsonl').exists():
        for case in ['richards','richards_super']:
            trials=[r['pair'] for r in rows(p/'rich.jsonl') if r['case']==case]
            for i,m in enumerate(['cpu_ns','wall_ns']):
                pair(stage,'Richards-controls',case,m,['base','tested'],[[x[i] for x in a] for a in trials])
    if (p/'newkeys.jsonl').exists():
        for v in rows(p/'newkeys.jsonl'):
            for i,metric in enumerate(['cpu_ns','wall_ns']):
                pair(stage,'fresh19-P5','two',v['op']+'_'+metric,['base','tested','_pickle'],[[x[i] for x in z] for z in v['samples']])
    if (p/'fresh.jsonl').exists():
        for v in rows(p/'fresh.jsonl'):
            for i,metric in enumerate(['cpu_ns','wall_ns']):
                pair(stage,'fresh-P5','two',v['op']+'_'+metric,['base','tested','_pickle'],[[x[i] for x in z] for z in v['samples']])
    for group in ('list','record'):
        data=defaultdict(list)
        for f in sorted(p.glob(group+'*.jsonl')):
            for v in rows(f):
                q=v['pairs']
                if f.name in (group+'1.jsonl',group+'3.jsonl'):q=[row[::-1] for row in q]
                data[v['mode']]+=q
        for op,q in data.items():
            for idx,metric in enumerate(('cpu_ns','wall_ns')):
                pair(stage,'interleaved-P5',group,op+'_'+metric,['base','tested'],[[a[idx],b[idx]] for a,b in q])
    if (p/'closepair.jsonl').exists():
        for v in rows(p/'closepair.jsonl'):
            for i,metric in enumerate(['cpu_ns','wall_ns']):
                values=[[a[i] for a in trial] for trial in v['samples']]
                pair(stage,'close-P5',v['case'],v['op']+'_'+metric,['base','tested','_pickle'],[row[:3]for row in values])
                pair(stage,'close-format',v['case'],v['op']+'_'+metric,['msgspec','tested'],[[row[3],row[1]]for row in values])
    grouped=defaultdict(list)
    for f in sorted(p.glob('pair-*.jsonl')):
        for v in rows(f):grouped[v['case'],v['op']]+=v['samples']
    for (case,op),raw in grouped.items():
        for i,metric in enumerate(['cpu_ns','wall_ns']):
            series=[[x[i] for x in z] for z in raw]
            pair(stage,'pickle-P5',case,op+'_'+metric,['base','tested','_pickle'],[r[:3] for r in series])
            pair(stage,'format-context',case,op+'_'+metric,['msgspec','tested'],[[r[3],r[1]] for r in series])
    grouped=defaultdict(list)
    for f in sorted(p.glob('verify-*.jsonl')):
        for v in rows(f):grouped[v['case'],v['op']]+=v['samples']
    for (case,op),raw in grouped.items():
        for i,metric in enumerate(['cpu_ns','wall_ns']):
            series=[[x[i] for x in z] for z in raw]
            pair(stage,'validation-P5',case,op+'_'+metric,['base','tested','_pickle'],[r[:3] for r in series])
            pair(stage,'format-validation',case,op+'_'+metric,['msgspec','tested'],[[r[3],r[1]] for r in series])
    grouped=defaultdict(list)
    for f in sorted(p.glob('guard-*.jsonl')):
        for v in rows(f):grouped[v['case'],v['op']]+=v['samples']
    for (case,op),raw in grouped.items():
        for i,metric in enumerate(['cpu_ns','wall_ns']):
            series=[[x[i] for x in z] for z in raw]
            pair(stage,'guard-P5',case,op+'_'+metric,['base','tested','published','previous','_pickle'],[r[:5] for r in series])
            pair(stage,'guard-format',case,op+'_'+metric,['msgspec','tested'],[[r[5],r[1]] for r in series])
    for name in ('cpu','matched'):
        f=p/(name+'.jsonl')
        if f.exists():
            for v in rows(f):pair(stage,name,v['case'],'batch_cpu_ms',['base','tested'],v['pairs'],1000)
    if (p/'word-phases.jsonl').exists():
        phases=defaultdict(list)
        for v in rows(p/'word-phases.jsonl'):
            phases[(v['op'],v['shapes'])].append(v['ns'])
        for (op,shapes),samples in phases.items():
            for i,label in enumerate(('cold','before','training','hot','rotating')):
                pair(stage,'word-P5-'+str(shapes),label,op+'_wall_ns',['base','tested'],[[a[i],b[i]] for a,b in samples])
    if (p/'confirm.jsonl').exists():
        for v in rows(p/'confirm.jsonl'):pair(stage,'confirm-P'+str(v['protocol']),v['workload'],v['op']+'_wall_us',['_pickle','tested'],v['pairs_seconds'],1e6)
    if (p/'validate.jsonl').exists():
        for v in rows(p/'validate.jsonl'):pair(stage,'final-P'+str(v['protocol']),v['workload'],v['op']+'_wall_us',['_pickle','tested'],v['pairs_seconds'],1e6)
    pressure=defaultdict(list)
    for f in sorted(p.glob('pressure-*.jsonl')):
        for v in rows(f):
            if 'case' in v:pressure[v['case'],v['op']]+=v['samples']
    for (case,op),samples in pressure.items():
        for i,metric in enumerate(['cpu_ns','wall_ns']):
            pair(stage,'pressure-P5',case,op+'_'+metric,['base','tested','_pickle'],[[x[i] for x in z] for z in samples])
    if (p/'poly.jsonl').exists():
        data=defaultdict(list)
        for f in sorted(p.glob('poly*.jsonl')):
            for v in rows(f):
                data[(v['op'],v.get('n'))]+=v.get('samples',v.get('cold'))
        for (op,n),samples in data.items():
            v=dict(op=op,n=n)
            v['cold' if n is None else 'samples']=samples
            if 'cold' in v:
                for index,case in [(0,'first'),(-1,'plan-install')]:
                    pair(stage,'cold-plan',case,v['op']+'_wall_ns',['base','tested'],[[a[index],b[index]] for a,b in v['cold']])
            else:
                for i,metric in enumerate(['cpu_ns','wall_ns']):
                    pair(stage,'shapes-P5',str(v['n']),v['op']+'_'+metric,['base','tested','_pickle'],[[x[i] for x in z] for z in v['samples']])
    for r in rows(p/'objects.jsonl') if (p/'objects.jsonl').exists() else []:
        for i,metric in enumerate(('cpu_ns','wall_ns')):
            pair(stage,'objects-P5',r['case'],r['op']+'_'+metric,['base','tested','published','_pickle'],[[x[i] for x in z] for z in r['samples']])
    for family in ('digits','fixed','limits','bitmix'):
        data=defaultdict(list)
        for f in sorted(p.glob(family+'-*.jsonl')):
            for r in rows(f):
                data[r['case']].extend([r['values']] if family!='fixed' else r['samples'])
        for name,samples in data.items():
            for i,metric in enumerate(('cpu_ns','wall_ns')):
                values=[[x[i] for x in z] for z in samples]
                if family!='fixed':
                    pair(stage,'trial-add' if family=='digits' else ('boundary-add' if family=='limits' else 'bitmix-control'),name,metric,['merged','tested','published','CPython'],values)
                else:
                    pair(stage,'long-fixed-P5',name,'loads_'+metric,['base','tested','published','_pickle'],[r[:4] for r in values])
                    pair(stage,'long-fixed-format',name,'loads_'+metric,['msgspec','tested'],[[r[4],r[1]] for r in values])
    for f in sorted(p.glob('events-*.jsonl')):
        engine=f.stem.split('-',1)[1]
        for r in rows(f):
            for i,metric in enumerate(('cpu_ns','wall_ns')):
                pair(stage,'proxy-'+engine,r['case'],r['mode']+'_'+metric,['CPython','tested'],[[t[0][i],t[1][i]] for t in r['samples']])
    for r in rows(p/'pages.jsonl') if (p/'pages.jsonl').exists() else []:
        put(stage,'anonymous-rx',str(r['slots']),'P'+str(r['protocol'])+'_bytes',r['engine'],[r['jit_rx_bytes_delta']])
    inputs=sorted((root/phase).glob('*.jsonl'))+sorted((root/(phase+'-integers')).glob('*.jsonl'))
    if root.name=='dual' and phase=='clean':inputs+=sorted((root/'alternate').glob('*.jsonl'))
    for f in inputs:
        if f.name=='runmeta.jsonl':
            for item in rows(f):
                if item['returncode']!=0:continue
                for field in ('rss_kib','wall','cpu'):
                    put(stage,'process-'+f.parent.name,item['runtime'],field,item['runtime'],[item[field]])
            continue
        for v in rows(f):
            key=f.stem
            if key in ('base','tramp','previous') and v['engine']=='_pickle' and key!='tramp':continue
            if key in ('base','tramp','previous'):e='_pickle' if v['engine']=='_pickle' else ('tested' if key=='tramp' else key)
            else:e=key+' '+v['engine']
            cat=('formats' if key=='formats' else 'array' if key=='array' else ('compiler-adapter' if key in ('cython','nuitka','numba') else 'warmed'))
            if f.parent.name=='alternate':cat='alternate-'+cat
            if v['protocol'] is not None:cat+='-P'+str(v['protocol'])
            for op in ('dumps','loads'):put(stage,cat,v['workload'],op+'_wall_us',e,v[op],1e6)
# Include the matched Python 3 control in its own comparison groups.
for (stage,group,case,metric),eng in list(bins.items()):
    if group.startswith("compiler-adapter-P") or group=="formats":
        ref=bins.get((stage, "warmed-"+group.split("-")[-1] if group!="formats" else "warmed-P5",case,metric),{})
        if "tested" in ref:
            put(stage,group,case,metric,"tested",ref["tested"])
def table(file,header,items):
    with open(file,'w',newline='') as f:
        w=csv.writer(f,lineterminator=chr(10));w.writerow(header.split());w.writerows(items)
stats=[];geo=defaultdict(list)
for (stage,group,case,metric),eng in sorted(bins.items()):
    for name,a in eng.items():
        m=med(a);ratio=med(eng['tested']) and m/med(eng['tested']) if 'tested' in eng and med(eng['tested']) else ''
        rank=1+sum(med(z)<m for z in eng.values())
        if group.startswith('process-') or metric.startswith('warmup'):rank=''
        stats.append([stage,group,case,metric,name,len(a),m,med([abs(x-m) for x in a]),sorted(a)[math.ceil(.95*len(a))-1],st.pstdev(a),rank,ratio])
        if ratio and name!='tested' and group not in ('allocation','anonymous-rx') and not metric.startswith('warmup'):geo[stage,group,metric,name].append(ratio)
table('timings.csv','stage group case metric engine count median mad p95 stddev rank speedup_tested',stats)
table('paired.csv','stage group case metric comparator n tested_faster paired_median_speedup sign_p_two_sided_unadjusted',paired)
table('geomeans.csv','stage group metric comparator cases speedup_tested',[(*k,len(a),st.geometric_mean(a)) for k,a in sorted(geo.items())])
