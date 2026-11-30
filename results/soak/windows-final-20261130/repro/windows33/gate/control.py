"""Focused500-file paired diagnostic, never qualification."""
import windows_controller as c
import os,time,pathlib,shutil,signal,traceback,json
from admission_counts import case_admission_ready
HARD=time.monotonic()+900
class Boundary(Exception):pass
def alarm(*args):raise Boundary('fixed900s admission boundary')
class Focused(c.Controller):
    def __init__(self):
        super().__init__();self.in_cleanup=False
        self.m['identity_mount']=c.CONFIG['mount_prefix']+'persist-00'
        self.m.update(kind='COMPOSITION33_NOT24H',scope='candidate29identity cases plus one timed500prepare/remount/verify under original concurrent workloads; all other casesNOTRUN',duration=900,admission_deadline_monotonic=HARD,timed=c.CONFIG['timed'],case_tag=c.CONFIG['case_tag'],selected_case_count=33,admission_threshold_per_group=20,suite_status={n:'NOTRUN' for n in ['other_basic0','other_basic1','peer','other_persistence']})
    def prepare(self):
        assert not (c.ROOT/'controller-state.json').exists(),'identity already attempted'
        assert (c.ROOT/'build.exit').read_text().strip()=='0'
        assert os.getuid()==1000 and os.getgid()==1000
        assert not any(k.startswith(('EFS_','LD_PRELOAD')) for k in os.environ),'unexpected override'
        for n in ['efsd','efs-fuse']:assert c.run(['pgrep','-x',n],check=False).returncode==1,'foreign '+n
        self.m['binaries']={n:c.digest(c.BUILD/n) for n in ['efsd','efs-fuse','efs-mgmt']}
        expected={x.split()[1]:x.split()[0] for x in (c.ROOT/'binary-sha256.txt').read_text().splitlines()};assert self.m['binaries']==expected
        self.m['versions']={n:c.run([c.BUILD/n,'--version']).stdout.strip() for n in expected};assert all(c.SOURCE in v for v in self.m['versions'].values())
        h=c.ROOT/'harness';h.mkdir()
        for n in ['service.py','workload.py','retry_tracker.py','continuous_coverage.py','store_usage.py']:shutil.copyfile(c.BUILD/'scripts/soak'/n,h/n)
        self.m['harness_hashes']={p.name:c.digest(p) for p in h.iterdir()}
        (c.ROOT/'extended').mkdir();(c.ROOT/'timing').mkdir();(c.ROOT/'posix').mkdir()
        for n in ['posix_suite.py','posix_persist.py']:
            shutil.copyfile(c.ROOT/'overlay'/n if self.m['timed'] else c.BUILD/'tests/posix'/n,c.ROOT/'posix'/n)
        if self.m['timed']:shutil.copyfile(c.ROOT/'overlay/timing500.py',c.ROOT/'posix/timing500.py')
        self.m['case_hashes']={p.name:c.digest(p) for p in (c.ROOT/'posix').iterdir()}
        self.m['identity_hashes']={n:c.digest(c.ROOT/n) for n in ['posix_identity.py','identity_probe.c','identity-probe']}
        self.m['suite_status']['identity']='SELECTED29'
        for g in self.groups:
            g.mkdir()
            for n in ['workload.py','retry_tracker.py']:shutil.copyfile(h/n,g/n)
            for suffix in ['a','b']:(g/('mount-'+suffix)).mkdir();self.mounts.append(g/('mount-'+suffix))
            c.write(g/'lease.json',{'allow_write':False,'valid_until':0})
        for i in range(3):(c.ROOT/('node'+str(i))/'store').mkdir(parents=True)
        from port_admission import probe_ports
        probe_ports(self.m['ports'],c.ROOT/'port-admission-refusal.json')
        assert c.guards(self.stats()),'prepare guards';self.record()
    def start_main(self):
        # Same normal member/client/worker commands and caps as frozen Controller.start,
        # omitting the root identity mount and every suite/extended-coverage unit.
        for i,port in enumerate(self.m['ports']):
            cmd=[c.BUILD/'efsd']+([] if i==0 else ['--join','127.0.0.1:19820','--listen'])+['127.0.0.1:'+str(port),c.ROOT/('node'+str(i))/'store','--quota','2G','--writers','2','--discovery-port','0']
            self.unit('node'+str(i),'512M',cmd)
        def ready():
            p=c.run([c.BUILD/'efs-mgmt','status','127.0.0.1:19820'],timeout=10,check=False)
            c.write(c.ROOT/'startup-status.json',{'time':time.time(),'rc':p.returncode,'text':p.stdout,'stderr':p.stderr})
            return p.returncode==0 and 'Cluster state: OK (3 up, 0 down)' in p.stdout and 'Protection: full' in p.stdout
        self.wait(ready,120,'three members ready')
        for i,g in enumerate(self.groups):
            for suffix in ('a','b'):
                name='client'+str(i)+suffix;m=g/('mount-'+suffix)
                self.unit(name,'250M',[c.BUILD/'efs-fuse','127.0.0.1:'+str(self.m['ports'][i]),m,'-f'])
                self.wait(lambda m=m:c.run(['mountpoint','-q',m],check=False).returncode==0,30,'mount '+name)
                c.run(['timeout','10','stat',m],timeout=12)
        d=self.stats();assert c.guards(d),'startup guards'
        assert all(self.active(n) for n in self.units),'startup unit failed'
        self.started=time.time();self.m.update(start=self.started,worker_admission='continuous, gated by unchanged90s leases and owner window',expected_finish=None)
        for i,g in enumerate(self.groups):c.write(g/'run.json',dict(self.m,remote_root=str(g),mode='continuous',end=None))
        self.lease(True)
        for i,g in enumerate(self.groups):
            self.unit('workload'+str(i),'250M',['python3',g/'workload.py','run',g/'mount-a',g/'mount-b','users-client'+str(i),g/'workload',str(self.started),'continuous'],g)
        self.m['unit_scopes']={n:'user' for n in self.units}
        c.write(c.ROOT/'run.json',self.m);self.record()
    def close(self):
        closed=super().close()
        # Join any root persistence wrapper left after an exceptional worker path.
        p=c.ROOT/'extended/persist-units.json'
        if p.exists():
            for unit in c.read(p):
                assert unit.startswith(c.CONFIG['unit_prefix']+'persist-')
                q=c.run(['sudo','-n','systemctl','show',unit,'-p','LoadState','--value'],check=False)
                if q.stdout.strip()!='not-found':
                    z=c.run(['sudo','-n','systemctl','stop',unit],timeout=30,check=False)
                    d=c.run(['sudo','-n','systemctl','show',unit,'-p','ActiveState','-p','Result','-p','ExecMainStatus','-p','ControlGroup'],check=False)
                    c.write(c.ROOT/(unit+'-closure.json'),{'stop_rc':z.returncode,'state':d.stdout})
                    if z.returncode or 'ActiveState=active' in d.stdout:closed=False
        return closed
x=Focused();closed=False;prepared=False;launched=False;admitted=None;snap={};last_counts=None;last_progress=time.monotonic()
signal.signal(signal.SIGALRM,alarm);signal.setitimer(signal.ITIMER_REAL,max(.001,HARD-time.monotonic()))
try:
    x.prepare();prepared=True;x.start_main()
    while True:
        snap=x.observe();c.write(c.ROOT/'latest.json',snap)
        if not c.guards(snap['guards']):raise RuntimeError('resource guard refused')
        if not all(v for n,v in snap['units'].items() if n not in ['extended-coverage','coverage0','coverage1']):raise RuntimeError('owned main service exited')
        for g in snap['groups']:
            w=g.get('workload',{})
            if w.get('stats',{}).get('fail',0) or w.get('issues'):raise RuntimeError('workload failures/issues')
        counts=tuple(g.get('workload',{}).get('stats',{}).get('pass',0) for g in snap['groups'])
        if counts!=last_counts:last_counts=counts;last_progress=time.monotonic()
        elif time.monotonic()-last_progress>90:raise RuntimeError('workload counters stalled90s')
        if not launched and case_admission_ready(snap):
            admitted={'wall':time.time(),'monotonic':time.monotonic(),'snapshot':snap,'threshold_per_group':20,'observed_counts':list(counts),'predicate':'case_admission_ready:bothgroups>=20'};c.write(c.ROOT/'case-admission.json',admitted)
            x.renew(snap);x.unit('extended-coverage','250M',['python3',c.ROOT/'cases.py',c.ROOT],system=True);launched=True
            x.m['unit_scopes']={n:'system' if n in x.system_units else 'user' for n in x.units};c.write(c.ROOT/'run.json',x.m)
        p=c.ROOT/'extended/state.json'
        if p.exists():
            s=c.read(p)
            if s['state']=='HALTED':raise RuntimeError('focused runner halted: '+s.get('error',''))
            if s['state']=='COMPLETE':
                if 'coverage0' not in x.units:
                    assert case_admission_ready(snap),'mtime context below20/group'
                    c.write(c.ROOT/'mtime-admission.json',{'wall':time.time(),'monotonic':time.monotonic(),'snapshot':snap,'observed_counts':list(counts),'threshold_per_group':20})
                    for i,g in enumerate(x.groups):x.unit('coverage'+str(i),'250M',['python3',c.ROOT/'mtime.py',c.ROOT,str(i)],g)
                    x.m['unit_scopes']={n:'system' if n in x.system_units else 'user' for n in x.units};c.write(c.ROOT/'run.json',x.m)
                ready=[g/'mtime/ready.json' for g in x.groups]
                if all(p.exists() for p in ready) and not (c.ROOT/'mtime-release.json').exists():
                    c.write(c.ROOT/'mtime-release.json',{'wall':time.time(),'monotonic':time.monotonic(),'ready':[c.read(p) for p in ready],'snapshot':snap,'observed_counts':list(counts)})
                done=[g/'mtime/result.json' for g in x.groups]
                for i,g in enumerate(x.groups):
                    if not x.active('coverage'+str(i)) and not done[i].exists():raise RuntimeError('mtime supervisor exited without result')
                if all(p.exists() for p in done):
                    results=[c.read(p) for p in done]
                    assert all(v.get('complete') and v.get('runner_returned_after_original_worker_reap') for v in results),'mtime incomplete/reap refusal'
                    overlap=max(v['start_monotonic'] for v in results)<min(v['end_monotonic'] for v in results)
                    c.write(c.ROOT/'mtime-concurrency.json',{'suite_intervals_overlap':overlap,'starts':[v['start_monotonic'] for v in results],'ends':[v['end_monotonic'] for v in results],'scope':'suite supervisor intervals; actual body dispatch/worker PID receipts retained separately'})
                    c.write(c.ROOT/'mtime-results.json',results)
                    assert overlap,'mtime suite intervals did not overlap; concurrent context unproven'
                    break
        if launched and not x.active('extended-coverage'):
            # A final state may have appeared after the preceding read.
            if not p.exists() or c.read(p)['state']!='COMPLETE':raise RuntimeError('focused service exited unexpectedly')
            # Root fixture complete; normal mtime supervisors remain authoritative.
        x.renew(snap);x.record();time.sleep(min(15,max(.001,HARD-time.monotonic())))
except BaseException as e:
    x.issues.append(type(e).__name__+': '+str(e));c.write(c.ROOT/'exception.json',{'error':traceback.format_exc(),'time':time.time()})
finally:
    signal.setitimer(signal.ITIMER_REAL,0);stop=time.time()
    if prepared:
        try:closed=x.close()
        except BaseException as e:x.issues.append('closure: '+str(e))
    p=c.ROOT/'extended/state.json';state=c.read(p) if p.exists() else {'state':'NOTRUN'}
    rows=[]
    for g in x.groups:
        p=g/'workload/status.json';rows.append(c.read(p) if p.exists() else {})
    if any(w.get('stats',{}).get('fail',0) or w.get('issues') for w in rows):x.issues.append('workload failures')
    case_fail=any(any(v[0]!='PASS' for v in state.get(phase,{}).get('rows',{}).values()) for phase in ['identity','prepare','verify'])
    mt=[c.read(g/'mtime/result.json') if (g/'mtime/result.json').exists() else {'complete':False} for g in x.groups]
    case_fail=case_fail or any(not v.get('complete') or any(row[0]!='PASS' for row in v.get('rows',{}).values()) for v in mt)
    result=dict(x.m,mtime=mt,admission=admitted,admission_stop=stop,actual_end=time.time(),closed=closed,issues=x.issues,groups=rows,focused=state,verdict='FAIL' if x.issues or not closed or case_fail else ('FOCUSED_CASES_COMPLETE' if state['state']=='COMPLETE' else 'INCOMPLETE'))
    c.write(c.ROOT/'diagnostic-result.json',result);x.record()
