"""External focused check; never edits the supplied frozen source/binaries."""
import argparse,ast,hashlib,json,os,platform,re,signal,socket,subprocess,sys,time
from pathlib import Path
from types import SimpleNamespace
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--port',type=int,required=True);args=p.parse_args()
source=args.source.resolve();work=args.work.resolve();work.mkdir(exist_ok=False)
env=dict(os.environ)
for key in list(env):
    if key.startswith(('EFS_','PYTHON')) or key in ('LD_PRELOAD','MAKEFLAGS','CPATH','PKG_CONFIG_PATH','LD_LIBRARY_PATH'):env.pop(key)
runtime=source.parent
env.update(EFS_TRANSPORT='tcp',EFS_FUSE_PREFIX=str(runtime/'fuse'),
    PKG_CONFIG_PATH=str(runtime/'fuse/lib64/pkgconfig'),LD_LIBRARY_PATH=str(runtime/'fuse/lib64'),
    CPATH=str(Path.home()/'efs-artifacts/t1t4-gate-prereqs-20261128/valgrind-headers/usr/include'),
    EFS_CLUSTER_SCRIPTS=str(Path.home()/'efs-artifacts/t1t4-gate-prereqs-20261128/cluster'))
assert (runtime/'fuse/lib64').is_dir()
for port in range(args.port,args.port+4):
    assert not 17432<=port<=17435
    with socket.socket() as listener:listener.bind(('127.0.0.1',port))
identity=dict(source=subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip(),
    tree=subprocess.check_output(['git','rev-parse','HEAD^{tree}'],cwd=source,text=True).strip(),
    python=sys.version,platform=platform.platform(),host=platform.node(),
    script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    environment={key:value for key,value in env.items() if key.startswith(('EFS_','CPATH','PKG_CONFIG_PATH','LD_LIBRARY_PATH'))})
sys.path.insert(0,str(source/'tests/live'))
from raft_form import form
from applied_checkpoint_replay import follower_status
class Options(SimpleNamespace):
    def __getattr__(self,name):return False
source_text=(source/'tests/live/gc_reclamation.py').read_text()
names={'start','stop','wait','wait_joined','form_cluster','place_single_host','run','status'}
nodes=[n for n in ast.parse(source_text).body if isinstance(n,ast.FunctionDef) and n.name in names]
assert len(nodes)==len(names)
traces=[]
def traced_run(argv,**kwargs):
    result=subprocess.run(argv,**kwargs)
    if 'raft-step-down' in list(map(str,argv)):
        traces.append(dict(argv=list(map(str,argv)),rc=result.returncode,stdout=result.stdout,stderr=result.stderr))
    return result
proxy=SimpleNamespace(run=traced_run,Popen=subprocess.Popen,CalledProcessError=subprocess.CalledProcessError,TimeoutExpired=subprocess.TimeoutExpired)
ns=dict(re=re,json=json,time=time,signal=signal,socket=socket,subprocess=proxy,form=form,
    source=source,work=work,a=Options(port=args.port,storage_roots=1,fixture_quota='1G'),
    roots=[work/('n%d'%i) for i in range(4)],joined=set(),servers=[],handles=[],env=env)
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source/'tests/live/gc_reclamation.py'),'exec'),ns)
identities={name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in ['tests/live/gc_reclamation.py','efsd','efs-mgmt']}
try:
    identity['binaries_and_helper']=identities
    (work/'identity.json').write_text(json.dumps(identity,indent=2))
    ns['start']();ns['wait_joined']();ns['form_cluster']()
    ns['place_single_host']();(work/'single-host-placement.json').rename(work/'initial-placement.json')
    endpoints=['127.0.0.1:%d'%(args.port+i) for i in range(4)]
    statuses=[follower_status(ns['run']([source/'efs-mgmt','raft-status',ep],capture_output=True,text=True).stdout) for ep in endpoints]
    target=statuses[0]['node_id'];leader=statuses[0]['groups'][0]
    assert leader['role']=='LEADER' and leader['leader']==target-1
    choices=[(i,s) for i,s in enumerate(statuses) if i and s['groups'][0]['hosted']==1 and s['groups'][0]['role']=='FOLLOWER' and leader['voters']&(1<<(s['node_id']-1))]
    assert choices,'no alternate owned voter'
    index,alternate=choices[0]
    ns['run']([source/'efs-mgmt','raft-step-down',endpoints[0],'0',str(alternate['node_id'])],capture_output=True,text=True,timeout=5)
    away=[]
    def moved():
        text=ns['run']([source/'efs-mgmt','raft-status',endpoints[0]],capture_output=True,text=True,timeout=5).stdout
        state=follower_status(text);away[:]=[text]
        return state['groups'][0]['role']=='FOLLOWER' and state['groups'][0]['leader']==alternate['node_id']-1
    ns['wait'](moved,'owned group0 leadership moved away',5)
    before=len(traces);started=time.monotonic();ns['place_single_host']();elapsed=time.monotonic()-started
    proof=json.loads((work/'single-host-placement.json').read_text())
    assert proof['transferred'] is True and proof['target_member']==target and elapsed<=5
    assert len(traces)==before+1 and traces[-1]['argv'][2:]==[endpoints[index],'0',str(target)],traces
    assert identities=={name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in identities}
    (work/'focused-proof.json').write_text(json.dumps(dict(identities=identities,elapsed=elapsed,target=target,alternate=alternate['node_id'],away=away,traces=traces,proof=proof),indent=2))
    print('Forced real checked transfer to discovered member within original5s PASS',flush=True)
finally:
    ns['stop'](strict=True)
    for handle in ns['handles']:handle.close()
