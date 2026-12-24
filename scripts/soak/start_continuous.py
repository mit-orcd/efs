#!/usr/bin/env python3
"""Launch one prepared continuous identity, once, with explicit failure latch.

On any failure admissions are revoked and owned workers asked to drain. This
does not claim closure: inspect startup.json and use the normal shutdown path.
"""
import hashlib
import inspect
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
from close_continuous import HOSTS, NAMES, validate
from closure_gate import atomic
from monitor import Monitor
from prepare_continuous import ssh, validate_harness_source

IP = dict(zip(HOSTS, ('192.168.2.11', '192.168.2.12', '192.168.2.13')))


def command(m, host, name):
    validate_harness_source(m)
    r = m['remote_root']
    if name == 'node':
        child = [r+'/bin/efsd'] + ([] if host == 'efs1' else ['--join',IP['efs1']+':19433','--listen'])
        child += [IP[host]+':19433',r+'/store','--quota','2G','--writers','2','--discovery-port','0']
        memory = '512M'
    elif name.startswith('client-'):
        child = [r+'/bin/efs-fuse', IP[host]+':19433',r+'/mount-'+name[-1],'-f']; memory='250M'
    elif name == 'workload':
        child = ['/usr/bin/python3',r+'/workload.py','run',r+'/mount-a',r+'/mount-b',
                 'users-'+host,r+'/workload',str(m['start']),'continuous']; memory='250M'
    elif name == 'coverage':
        child = ['/usr/bin/python3',r+'/continuous_coverage.py',r]; memory='250M'
    else:
        raise ValueError('unknown service')
    diagnostic = m.get('diagnostic')
    profile = ['--setenv=EFS_RPC_PROF=1'] if diagnostic and diagnostic['mode'] == 'many-close' and host == 'efs1' and name == 'client-b' else []
    if diagnostic and diagnostic['mode'] == 'put-attribution' and host == 'efs1' and name == 'client-b':
        profile = ['--setenv=EFS_PUT_PHASE_PATH='+r+'/put-phase.map']
    containment = []
    if diagnostic and diagnostic['mode'] == 'names-phase-only' and name == 'coverage':
        from diagnostic_containment import UNIT_PROPERTIES
        for prop in UNIT_PROPERTIES:
            containment += ['-p', prop]
    return ['sudo','-n','systemd-run','--unit='+m['units'][host][name],
            '--uid=efs','--gid=efs','-p','MemoryMax='+memory,'-p','Restart=no',
            '-p','StandardOutput=null','-p','StandardError=null','--setenv=EFS_TRANSPORT=tcp']+profile+containment+[
            '/usr/bin/python3',r+'/service.py',r,name,'--continuous']+child


def check_preparation(prepared, expected):
    # prepared_at is written locally after remote staging. Everything else,
    # including diagnostic scope, hashes and guards, must match exactly.
    def stable(m):
        return {key: value for key, value in m.items() if key != 'prepared_at'}
    if stable(prepared) != stable(expected):
        raise ValueError('remote preparation manifest mismatch')


class Backend:
    def __init__(self, local, manifest):
        self.local, self.m = Path(local), manifest
        self.monitor = None

    def preflight(self):
        m=self.m; r=m['remote_root']
        if shutil.disk_usage('/System/Volumes/Data').free <= 100*1024**3:
            raise ValueError('Mac free-space guard')
        for name in ('monitor.py','store_usage.py','snapshot_ring.py'):
            if hashlib.sha256((self.local/name).read_bytes()).hexdigest()!=m['harness_hashes'][name]:
                raise ValueError('local harness changed')
        # A remotely recorded run or even an inactive old unit prevents launch.
        code = inspect.getsource(check_preparation) + '\n' + '''import hashlib,json,pathlib,shutil,socket,subprocess
m=MANIFEST;r=pathlib.Path(m['remote_root'])
check_preparation(json.loads((r/'prepared.json').read_text()),m)
assert not (r/'run.json').exists() and not (r/'drain.request').exists()
assert not r.is_symlink() and r.resolve()==r
assert not any((r/'store').iterdir()), 'nonempty store'
for name,digest in dict(m['harness_hashes'],**{'bin/'+n:d for n,d in m['binaries'].items()}).items():
 if name in ('monitor.py','snapshot_ring.py'):continue
 assert hashlib.sha256((r/name).read_bytes()).hexdigest()==digest, name
assert shutil.disk_usage(r).free>5*1024**3 and shutil.disk_usage('/').free>1024**3
mem=int(next(l.split()[1] for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if l.startswith('MemAvailable:')))
assert mem>200*1024
assert json.loads((r/'lease.json').read_text())=={'valid_until':0,'allow_write':False}
assert str(r) not in pathlib.Path('/proc/mounts').read_text()
for u in m['units'][HOST].values():
 p=subprocess.run(['systemctl','show',u,'-p','LoadState','--value'],capture_output=True,text=True)
 assert p.stdout.strip()=='not-found', 'existing unit'
s=socket.socket();s.bind(('0.0.0.0',19433));s.close()
'''
        for host in HOSTS:
            ssh(host,'sudo -n -u efs python3 -',('MANIFEST='+repr(m)+'\nHOST='+repr(host)+'\n'+code).encode())

    def publish(self):
        for host in HOSTS:
            # Exclusive create: never overwrite a revision boundary.
            code='from pathlib import Path\np=Path('+repr(self.m['remote_root']+'/run.json')+')\nwith p.open("x") as f:f.write('+repr(json.dumps(self.m))+')\n'
            ssh(host,'sudo -n -u efs python3 -',code.encode())

    def start(self, host, name):
        if host=='efs1' and name=='node': # K498: the seed founds its cluster once, only without an identity
            r=self.m['remote_root']
            ssh(host,shlex.join(['sudo','-n','-u','efs','sh','-c',
                f'test -e {r}/store/mdraft/identity.bin || {r}/bin/efsd --init-cluster {IP[host]}:19433 {r}/store']))
        ssh(host,shlex.join(command(self.m,host,name)))

    def ready(self, phase):
        r=self.m['remote_root']
        try:
            if phase=='cluster':
                return ssh('efs1',f'sudo -n -u efs {r}/bin/efs-mgmt raft-status {IP["efs1"]}:19433').decode().count('voters=0x7')>=2
            for host in HOSTS[:2]:
                ssh(host,f'sudo -n -u efs mountpoint -q {r}/mount-a && sudo -n -u efs mountpoint -q {r}/mount-b')
            return True
        except subprocess.CalledProcessError:
            return False

    def start_monitor(self):
        self.monitor = subprocess.Popen([sys.executable,str(self.local/'monitor.py')],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        atomic(self.local/'monitor-owner.json',dict(pid=self.monitor.pid,source=self.m['source'],
               command=[sys.executable,str(self.local/'monitor.py')],created=time.time()))

    def admitted(self):
        if self.monitor.poll() is not None:
            raise RuntimeError('monitor exited during startup')
        try:
            d=json.loads((self.local/'latest.json').read_text())
        except FileNotFoundError:
            return False
        return d['allow_write'] and time.time()-d['time']<30 and all(
            d['lease_results'].get(h)=='granted' for h in HOSTS[:2])

    def healthy(self):
        if self.monitor.poll() is not None:
            raise RuntimeError('monitor exited before startup completed')
        for host,names in self.m['units'].items():
            for unit in names.values():
                state=ssh(host,'systemctl show '+unit+' -p ActiveState --value').decode().strip()
                if state in ('failed','inactive','deactivating'):
                    raise RuntimeError('owned unit exited during startup: '+unit)
                if state!='active':return False
        return True

    def deny(self):
        # Stop latch precedes revocation; monitor checks it before each grant.
        (self.local/'monitor.stop').touch()
        result=Monitor(self.local).shutdown('startup failed; inspect before closure')
        for host in HOSTS[:2]:
            try:ssh(host,'sudo -n -u efs touch '+self.m['remote_root']+'/drain.request')
            except Exception:pass
        return result


def start(local, factory=Backend, clock=time.time, sleep=time.sleep):
    local=Path(local).resolve()
    m=json.loads((local/'prepared.json').read_text());validate(m);validate_harness_source(m)
    if m.get('services_started') is not False or m.get('mode')!='continuous' or m.get('end') is not None:
        raise ValueError('not an unused continuous preparation')
    for name in ('run.json','startup.json','monitor.stop','monitor-complete.json'):
        if (local/name).exists():raise ValueError('existing launch/stop: inspect; never restart')
    backend=factory(local,m)
    backend.preflight()
    m.update(start=clock()+120,services_started=True)
    receipt=dict(source=m['source'],harness_source=m['harness_source'],
                 harness_hashes=m.get('harness_hashes',{}),remote_root=m['remote_root'],state='STARTING',attempted=[])
    if 'diagnostic' in m:
        receipt['diagnostic'] = m['diagnostic']
    with (local/'run.json').open('x') as f:json.dump(m,f,indent=2)
    def save():atomic(local/'startup.json',receipt)
    def launch(host,name):
        receipt['attempted'].append([host,name]);save() # record before ambiguous SSH
        backend.start(host,name)
    def wait(check):
        for _ in range(30):
            if check():return
            sleep(1)
        raise RuntimeError('startup readiness timeout')
    try:
        save();backend.publish()
        for host in HOSTS:launch(host,'node')
        wait(lambda:backend.ready('cluster'))
        for host in HOSTS[:2]:
            for name in ('client-a','client-b'):launch(host,name)
        wait(lambda:backend.ready('mounts'))
        backend.start_monitor();wait(backend.admitted)
        for host in HOSTS[:2]:launch(host,'workload')
        launch('efs1','coverage')
        wait(backend.healthy)
        receipt['state']='RUNNING';save()
        return receipt
    except BaseException as exc:
        receipt.update(state='FAILED_DRAIN_REQUIRED',error=type(exc).__name__+': '+str(exc)[:256])
        try:receipt['revocation']=backend.deny()
        except Exception as error:receipt['revocation_error']=str(error)[:256]
        save()
        raise


if __name__=='__main__':
    print(json.dumps(start(sys.argv[1])))
