"""Alternate fresh interpreter pairs on one CPU. Each child runs one complete workload set."""
import sys,os,subprocess,time,statistics,resource,json
def test():
    start=time.perf_counter_ns()
    import psyco, pickle, _pickle, cPickle
    ready=time.perf_counter_ns()
    assert pickle is cPickle and pickle.dumps is not _pickle.dumps
    obj=[[list(range(10)),list(range(10))] for i in range(10)]
    data=pickle.dumps(obj,5)
    assert pickle.loads(data)==obj and data==_pickle.dumps(obj,5)
    first=time.perf_counter_ns()
    rows=[{'id':i,'price':i/3.,'ok':True} for i in range(24)]
    out=dict(import_ns=ready-start,first_ns=first-start)
    for case,x in [('pickle_list',obj),('records',rows),('nested',{'nested':rows,'misc':(b'x',None,-0.0,2**80)})]:
        b=_pickle.dumps(x,5)
        assert b==pickle.dumps(x,5) and x==pickle.loads(b)
        for op,f,args in [('dumps',pickle.dumps,(x,5)),('loads',pickle.loads,(b,))]:
            for i in range(100): f(*args)
            t=time.process_time_ns()
            w=time.perf_counter_ns()
            for i in range(2500):f(*args)
            out[case+'/'+op+'/wall_ns']=(time.perf_counter_ns()-w)/2500
            out[case+'/'+op+'/cpu_ns']=(time.process_time_ns()-t)/2500
    out['rss_kib']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(out))
if __name__=='__main__':
    if len(sys.argv)==1:
        test()
    else:
        os.sched_setaffinity(0,{4})
        for i in range(25):
            for label in ([0,1] if i%2 else [1,0]):
                env=dict(os.environ,PYTHONPATH=sys.argv[1+label],PYTHONHASHSEED='1',PYTHON_JIT='0')
                t=time.perf_counter_ns()
                v=json.loads(subprocess.check_output([sys.executable,'-S',__file__],timeout=15,env=env))
                print(json.dumps(dict(round=i,engine=['base','candidate'][label],wall_total=time.perf_counter_ns()-t,**v)),flush=True)
