#!/usr/bin/env python3
"""Task-owned WSL adapter; exact committed normal workloads, 24h, private units.
Not a replacement for historical Windows evidence. No product or harness edits.
"""
import datetime, fcntl, hashlib, json, os, pathlib, shutil, socket, subprocess, sys, time, traceback
CONFIG=json.loads(pathlib.Path(__file__).with_name('qualification-config.json').read_text())
SOURCE=CONFIG['source']
IDENTITY=CONFIG['identity']
ROOT=pathlib.Path(CONFIG['remote_root'])
BUILD=pathlib.Path(CONFIG['build_root'])
DURATION=86400
GIB=1024**3

def write(p,v):
    p=pathlib.Path(p); q=p.with_suffix(p.suffix+'.tmp');q.write_text(json.dumps(v,indent=2,default=str)+'\n');os.replace(q,p)
def read(p):return json.loads(pathlib.Path(p).read_text())
def digest(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def run(cmd,timeout=60,check=True):
    p=subprocess.run([str(x) for x in cmd],capture_output=True,text=True,timeout=timeout)
    if check and p.returncode:raise RuntimeError(str(cmd)+': '+p.stdout[-500:]+p.stderr[-500:])
    return p

def guards(d):
    return d['free']>5*GIB and d['os_free']>GIB and d['mem_kib']>200*1024 and all(n<6*GIB for n in d['stores'])

def verdict(elapsed,issues,closed,progress,coverage):
    if issues:return 'FAIL'
    if elapsed<DURATION or not closed or not progress or not coverage:return 'INCOMPLETE'
    return 'PASS'

class Controller:
    def __init__(self):
        self.system_units=set();self.units={};self.issues=[];self.started=None;self.groups=[ROOT/'client0',ROOT/'client1'];self.mounts=[]
        self.m={'identity':IDENTITY,'source':SOURCE,'tree':CONFIG['tree'],'scope':'one Windows WSL2 AlmaLinux host, latest pinned devel normal binaries, TCP/default direct IO; original full POSIX plus 29 multi-UID/ACL/native-exec cases, full peer suite and remount persistence; no power-loss or hardware-RDMA claim','duration':DURATION,'build_root':str(BUILD),'fixture_uid':os.getuid(),'fixture_gid':os.getgid(),'identity_mount':CONFIG['mount_prefix']+'identities','unit_prefix':CONFIG['unit_prefix'],'mount_prefix':CONFIG['mount_prefix'],'units':self.units,'controller_sha256':digest(__file__),'guards':{'data_free':5*GIB,'os_free':GIB,'mem_available_kib':200*1024,'store_per_member':6*GIB,'lease_seconds':90},'quota':'2G','ports':[19820,19821,19822],'memory_max':{'node':'512M','client':'250M','workload':'250M','coverage':'250M','identity_client':'250M','extended_coverage':'250M','persist_client':'250M'}}
    def ctl(self,name):return ['sudo','-n','systemctl'] if name in self.system_units else ['systemctl','--user']

    def record(self):write(ROOT/'controller-state.json',dict(self.m,issues=self.issues,time=time.time(),started=self.started))
    def unit(self,name,memory,cmd,logroot=ROOT,system=False):
        unit=CONFIG['unit_prefix']+name
        if system:self.system_units.add(name)
        assert run(self.ctl(name)+['show',unit,'-p','LoadState','--value'],check=False).stdout.strip()=='not-found',unit
        self.units[name]=unit;self.record()
        run((['sudo','-n','systemd-run'] if system else ['systemd-run','--user'])+['--unit='+unit,'-p','MemoryMax='+memory,'-p','Restart=no','-p','KillMode=control-group','-p','StandardOutput=null','-p','StandardError=null','--setenv=EFS_TRANSPORT=tcp','/usr/bin/python3',ROOT/'harness/service.py',logroot,name,'--continuous',*cmd])
    def active(self,name):return run(self.ctl(name)+['is-active',self.units[name]],check=False).stdout.strip()=='active'
    def wait(self,predicate,seconds,label):
        end=time.monotonic()+seconds
        while True:
            if predicate():return
            if time.monotonic()>=end:raise RuntimeError('deadline: '+label)
            time.sleep(.2)
    def stats(self):
        sys.path.insert(0,str(ROOT/'harness'));from store_usage import store_bytes
        return {'free':shutil.disk_usage(ROOT).free,'os_free':shutil.disk_usage('/').free,'mem_kib':int(next(x.split()[1] for x in pathlib.Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:'))),'stores':[store_bytes(ROOT/('node'+str(i))/'store') for i in range(3)]}
    def renew(self,observation):
        if not guards(observation['guards']):raise RuntimeError('resource guard refused')
        self.lease(True)

    def lease(self,allow):
        for g in self.groups:write(g/'lease.json',{'allow_write':allow,'valid_until':time.time()+90 if allow else 0})
    def prepare(self):
        assert not (ROOT/'controller-state.json').exists(),'identity already attempted'
        assert (ROOT/'build.exit').read_text().strip()=='0','build not successful'
        for name in ('efsd','efs-fuse'):
            assert run(['pgrep','-x',name],check=False).returncode==1,'foreign '+name
        assert not any(k.startswith(('EFS_','LD_PRELOAD')) for k in os.environ),'unexpected override'
        assert shutil.disk_usage(ROOT).free>5*GIB
        held=[]
        try:
            for port in self.m['ports']:
                s=socket.socket();s.bind(('127.0.0.1',port));held.append(s)
        finally:
            for s in held:s.close()
        self.m['binaries']={name:digest(BUILD/name) for name in ('efsd','efs-fuse','efs-mgmt')}
        expected={line.split()[1]:line.split()[0] for line in (ROOT/'binary-sha256.txt').read_text().splitlines()}
        assert self.m['binaries']==expected,'fresh binary hash mismatch'
        self.m['versions']={name:run([BUILD/name,'--version']).stdout.strip() for name in self.m['binaries']}
        assert all(SOURCE in v for v in self.m['versions'].values()),'binary identity mismatch'
        h=ROOT/'harness';h.mkdir()
        names=('service.py','workload.py','retry_tracker.py','continuous_coverage.py','store_usage.py')
        for name in names:
            selected=ROOT/'patch/store_usage.py' if name=='store_usage.py' else BUILD/'scripts/soak'/name
            shutil.copyfile(selected,h/name)
        patch_manifest=read(ROOT/'patch-manifest.json')
        assert digest(h/'store_usage.py')==patch_manifest['sha256'],'patch identity mismatch'
        assert digest(BUILD/'scripts/soak/store_usage.py')==patch_manifest['base_sha256'],'unexpected base harness'
        self.m['store_usage_patch']=patch_manifest
        self.m['harness_overlay']=read(ROOT/'harness-overlay.json')
        self.m['harness_hashes']={name:digest(h/name) for name in names}
        shutil.copyfile(ROOT/'patch/extended_coverage.py',h/'extended_coverage.py')
        self.m['harness_hashes']['extended_coverage.py']=digest(h/'extended_coverage.py')
        (ROOT/'posix').mkdir();(ROOT/'extended').mkdir()
        for name in ('posix_suite.py','posix_persist.py','posix_2client.py'):
            shutil.copyfile(BUILD/'tests/posix'/name,ROOT/'posix'/name)
        shutil.copyfile(ROOT/'patch/posix_identity.py',ROOT/'posix/posix_identity.py')
        self.m['extended_hashes']={name:digest(ROOT/'posix'/name) for name in ('posix_suite.py','posix_persist.py','posix_2client.py','posix_identity.py')}
        self.m['identity_helper_sha256']=digest(ROOT/'identity-probe')
        self.m['unit_scopes']={}
        pathlib.Path(self.m['identity_mount']).mkdir()
        self.m['posix_sha256']=digest(BUILD/'tests/posix/posix_suite.py')
        for g in self.groups:
            g.mkdir();(g/'posix').mkdir()
            for name in ('workload.py','retry_tracker.py','continuous_coverage.py'):shutil.copyfile(h/name,g/name)
            shutil.copyfile(BUILD/'tests/posix/posix_suite.py',g/'posix/posix_suite.py')
            for suffix in ('a','b'):(g/('mount-'+suffix)).mkdir();self.mounts.append(g/('mount-'+suffix))
            write(g/'lease.json',{'allow_write':False,'valid_until':0})
        for i in range(3):(ROOT/('node'+str(i))/'store').mkdir(parents=True)
        self.record()
    def start(self):
        for i,port in enumerate(self.m['ports']):
            cmd=[BUILD/'efsd']+([] if i==0 else ['--join','127.0.0.1:19820','--listen'])+['127.0.0.1:'+str(port),ROOT/('node'+str(i))/'store','--quota','2G','--writers','2','--discovery-port','0']
            self.unit('node'+str(i),'512M',cmd)
        def ready():
            p=run([BUILD/'efs-mgmt','status','127.0.0.1:19820'],timeout=10,check=False)
            write(ROOT/'startup-status.json',{'time':time.time(),'rc':p.returncode,'text':p.stdout,'stderr':p.stderr})
            return p.returncode==0 and 'Cluster state: OK (3 up, 0 down)' in p.stdout and 'Protection: full' in p.stdout
        self.wait(ready,120,'three members ready')
        for i,g in enumerate(self.groups):
            for suffix in ('a','b'):
                name='client'+str(i)+suffix;m=g/('mount-'+suffix)
                self.unit(name,'250M',[BUILD/'efs-fuse','127.0.0.1:'+str(self.m['ports'][i]),m,'-f'])
                self.wait(lambda m=m:run(['mountpoint','-q',m],check=False).returncode==0,30,'mount '+name)
                run(['timeout','10','stat',m],timeout=12)
        identity_mount=pathlib.Path(self.m['identity_mount'])
        self.unit('identity-client','250M',[BUILD/'efs-fuse','127.0.0.1:19820',identity_mount,'-f','-o','allow_other,nosuid,nodev'],system=True)
        self.wait(lambda:run(['mountpoint','-q',identity_mount],check=False).returncode==0,30,'identity mount')
        self.mounts.append(identity_mount)
        d=self.stats();assert guards(d),'startup guards'
        assert all(self.active(n) for n in self.units),'startup unit failed'
        self.started=time.time();self.m.update(start=self.started,expected_finish=self.started+DURATION,start_utc=datetime.datetime.fromtimestamp(self.started,datetime.timezone.utc).isoformat());self.record()
        # The unchanged coverage daemon requires a continuous manifest; this outer
        # controller enforces the finite 86400s admission boundary and drains it.
        for i,g in enumerate(self.groups):
            write(g/'run.json',dict(self.m,remote_root=str(g),mode='continuous',end=None))
        write(ROOT/'run.json',self.m)
        self.lease(True)
        for i,g in enumerate(self.groups):
            self.unit('workload'+str(i),'250M',['python3',g/'workload.py','run',g/'mount-a',g/'mount-b','users-client'+str(i),g/'workload',str(self.started),str(DURATION)],g)
            self.unit('coverage'+str(i),'250M',['python3',g/'continuous_coverage.py',g],g)
        self.unit('extended-coverage','250M',['python3',ROOT/'harness/extended_coverage.py',ROOT],system=True)
        self.m['unit_scopes']={n:'system' if n in self.system_units else 'user' for n in self.units}
        write(ROOT/'run.json',self.m)
    def observe(self):
        d=self.stats();snap={'time':time.time(),'elapsed':time.time()-self.started,'guards':d,'units':{n:self.active(n) for n in self.units},'groups':[]}
        for g in self.groups:
            row={}
            for key,path in [('workload',g/'workload/status.json'),('coverage',g/'coverage-state.json')]:
                if path.exists():row[key]=read(path)
            snap['groups'].append(row)
        if (ROOT/'extended/state.json').exists():snap['extended']=read(ROOT/'extended/state.json')
        return snap
    def close(self):
        self.lease(False)
        for g in self.groups:(g/'drain.request').touch()
        # Original coverage outer bound1200s plus its10s termination wait.
        for n in [n for n in self.units if n.startswith(('workload','coverage','extended'))]:
            try:self.wait(lambda n=n:not self.active(n),1210,'drain '+n)
            except Exception as e:self.issues.append(str(e));return False
        active_persist=ROOT/'extended/active-persist.json'
        if active_persist.exists():
            live=read(active_persist)
            if not live.get('closed'):
                assert live['mount'].startswith(CONFIG['mount_prefix']+'persist-') and live['unit'].startswith(CONFIG['unit_prefix']+'persist-')
                p=subprocess.run(['sudo','-n','bash','scripts/client.sh','stop',live['mount']],cwd=BUILD,capture_output=True,text=True,timeout=660)
                write(ROOT/'persist-final-stop.json',{'rc':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
                if p.returncode:self.issues.append('persist closure failed');return False
        for m in self.mounts:
            prefix=['sudo','-n'] if str(m)==self.m['identity_mount'] else []
            p=subprocess.run(prefix+['bash','scripts/client.sh','stop',str(m)],cwd=BUILD,capture_output=True,text=True,timeout=660)
            write(ROOT/('stop-'+m.parent.name+'-'+m.name+'.json'),{'rc':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
            if p.returncode:self.issues.append('clean client stop failed '+str(m));return False
        for n in [n for n in self.units if n.startswith('node')]:
            p=run(['systemctl','--user','stop',self.units[n]],timeout=60,check=False)
            if p.returncode:self.issues.append('member stop failed '+n);return False
        units={n:run(self.ctl(n)+['show',u,'-p','ActiveState','-p','Result','-p','ExecMainStatus','-p','ControlGroup'],check=False).stdout for n,u in self.units.items()}
        closed=not any(self.active(n) for n in self.units) and all(run(['mountpoint','-q',m],check=False).returncode!=0 for m in self.mounts)
        write(ROOT/'closure.json',{'closed':closed,'units':units,'time':time.time()});return closed
    def execute(self):
        self.prepare();closed=False;snap={}
        try:
            self.start()
            while time.time()<self.started+DURATION:
                snap=self.observe();write(ROOT/'latest.json',snap)
                if time.time()>=self.started+DURATION:break
                minute=int(snap['elapsed']//60)
                if minute%5==0:write(ROOT/('checkpoint-%04d.json'%minute),snap)
                if not guards(snap['guards']):raise RuntimeError('resource guard refused')
                if not all(snap['units'].values()):raise RuntimeError('owned service exited before duration')
                for row in snap['groups']:
                    if row.get('workload',{}).get('stats',{}).get('fail',0) and 'workload failures' not in self.issues:self.issues.append('workload failures')
                    c=row.get('coverage',{})
                    if c.get('failures') and 'POSIX failures' not in self.issues:self.issues.append('POSIX failures')
                    if c.get('state','').startswith('HALTED'):raise RuntimeError('coverage halted '+c['state'])
                extended=snap.get('extended',{})
                if extended.get('failures') and 'extended POSIX failures' not in self.issues:self.issues.append('extended POSIX failures')
                if extended.get('state')=='HALTED':raise RuntimeError('extended coverage halted: '+extended.get('error',''))
                self.renew(snap)
                self.record();time.sleep(15)
        except BaseException as e:
            self.issues.append(type(e).__name__+': '+str(e));write(ROOT/'exception.json',{'error':traceback.format_exc(),'time':time.time()})
        finally:
            elapsed=0 if self.started is None else time.time()-self.started
            try:closed=self.close()
            except BaseException as e:self.issues.append('closure: '+str(e))
            rows=[]
            for g in self.groups:
                row={}
                for k,p in [('workload',g/'workload/status.json'),('coverage',g/'coverage-state.json')]:
                    if p.exists():row[k]=read(p)
                rows.append(row)
            progress=all(r.get('workload',{}).get('stats',{}).get('pass',0)>0 for r in rows)
            for r in rows:
                if r.get('workload',{}).get('stats',{}).get('fail',0) and 'workload failures' not in self.issues:self.issues.append('workload failures')
                if r.get('coverage',{}).get('failures') and 'POSIX failures' not in self.issues:self.issues.append('POSIX failures')
            coverage=all(not r.get('coverage',{}).get('totals',{}).get('NOTRUN',0) and not r.get('coverage',{}).get('totals',{}).get('SKIP',0) and r.get('coverage',{}).get('rounds',0)>=18 and not r.get('coverage',{}).get('missed_rounds',1) and not r.get('coverage',{}).get('safety_notrun',1) for r in rows)
            extended=read(ROOT/'extended/state.json') if (ROOT/'extended/state.json').exists() else {}
            if extended.get('failures') and 'extended POSIX failures' not in self.issues:self.issues.append('extended POSIX failures')
            coverage=coverage and extended.get('rounds',0)>=18 and not extended.get('notrun') and not extended.get('missed_rounds',1)
            result=dict(self.m,extended=extended,actual_end=time.time(),elapsed=elapsed,closed=closed,issues=self.issues,groups=rows,verdict=verdict(elapsed,self.issues,closed,progress,coverage))
            write(ROOT/'result.json',result);self.record()

if __name__=='__main__':
    if sys.argv[1:] == ['--self-test']:
        assert guards({'free':6*GIB,'os_free':2*GIB,'mem_kib':300*1024,'stores':[GIB]*3})
        assert not guards({'free':5*GIB,'os_free':2*GIB,'mem_kib':300*1024,'stores':[GIB]*3})
        assert verdict(86399,[],True,True,True)=='INCOMPLETE'
        assert verdict(86400,['original failure'],True,True,True)=='FAIL'
        assert verdict(86400,[],False,True,True)=='INCOMPLETE'
        assert verdict(86400,[],True,True,True)=='PASS'
        print('controller guard and terminal-verdict checks passed')
    else:
        with (ROOT/'controller.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);Controller().execute()
