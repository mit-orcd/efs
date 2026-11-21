#!/usr/bin/env python3
"""Resumable normal shutdown of one manifest-owned continuous fixture.

No forced/lazy unmount. Explicit --prune requires saved final outcomes and
fresh remote closure verification before allowlisted raw-store deletion.
"""
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from closure_gate import atomic, step as admission_gate

HOSTS = ('efs1', 'efs2', 'efs3')
NAMES = {'efs1': ('node', 'client-a', 'client-b', 'workload', 'coverage'),
         'efs2': ('node', 'client-a', 'client-b', 'workload'), 'efs3': ('node',)}

# Sent on stdin: the inspection process itself has no fixture root in cmdline.
REMOTE = r'''
import json,pathlib,subprocess,sys
m,host,action,name=json.loads(sys.stdin.readline())
r=pathlib.Path(m['remote_root']);source=m['source']
if action=='recover-unstarted-manifest':
 assert not r.is_symlink() and r.resolve()==r
 prepared=json.loads((r/'prepared.json').read_text())
 for k in ('identity','source','remote_root','binaries','units'):
  assert prepared[k]==m[k], 'foreign preparation'
 assert str(r) not in pathlib.Path('/proc/mounts').read_text()
 for p in pathlib.Path('/proc').glob('[0-9]*/cmdline'):
  try:b=p.read_bytes()
  except FileNotFoundError:continue
  assert str(r).encode() not in b, 'owned process still live'
 for u in m['units'][host].values():
  p=subprocess.run(['systemctl','show',u,'-p','LoadState','--value'],capture_output=True,text=True)
  assert p.stdout.strip()=='not-found', 'unit exists despite no recorded attempt'
 if not (r/'run.json').exists():
  with (r/'run.json').open('x') as f:json.dump(m,f)
actual=json.loads((r/'run.json').read_text())
assert actual['source']==source and actual['remote_root']==str(r), 'foreign remote manifest'
assert not r.is_symlink() and r.resolve()==r, 'root symlink'
units=m['units'][host]
def state(n):
 u=units[n]
 p=subprocess.run(['systemctl','show',u,'-p','LoadState','-p','ActiveState','-p','User','-p','Group','-p','ExecStart','-p','ControlGroup'],capture_output=True,text=True,check=True)
 d=dict(line.split('=',1) for line in p.stdout.splitlines() if '=' in line)
 if d.get('LoadState')=='not-found': return 'absent'
 assert d.get('User')=='efs' and d.get('Group')=='efs', 'unit owner mismatch'
 assert str(r)+'/service.py '+str(r)+' '+n+' --continuous ' in d.get('ExecStart',''), 'unit command mismatch'
 assert d.get('ControlGroup') in ('','/system.slice/'+u), 'unit cgroup mismatch'
 return d.get('ActiveState','unknown')
def read(n):
 p=r/n
 if not p.exists():return None
 assert p.stat().st_size<=1048576, 'oversize compact receipt'
 return json.loads(p.read_text())
def live():
 mounts=[line.split()[1] for line in pathlib.Path('/proc/mounts').read_text().splitlines() if line.split()[1]==str(r) or line.split()[1].startswith(str(r)+'/')]
 processes=[]
 for p in pathlib.Path('/proc').glob('[0-9]*/cmdline'):
  try:b=p.read_bytes()
  except FileNotFoundError:continue
  if str(r).encode() in b:processes.append(int(p.parent.name))
 return dict(mounts=mounts,processes=processes)
if action=='recover-unstarted-manifest':
 assert actual==m, 'conflicting run manifest'
 out={'recovered':True,'services_started':False}
elif action=='inspect':
 out=dict(units={n:state(n) for n in units}, workload=read('workload/status.json'),coverage=read('coverage-state.json'),live=live())
elif action=='unmount':
 assert name in ('a','b') and host in ('efs1','efs2')
 mount=str(r/('mount-'+name))
 p=subprocess.run(['sudo','-n','-u','efs','mountpoint','-q',mount])
 if p.returncode==0:subprocess.run(['sudo','-n','-u','efs','fusermount3','-u',mount],check=True)
 else:assert p.returncode==32, 'mount inspection failed'
 out={'unmounted':name}
elif action=='stop':
 assert name=='node', 'only node explicit stop permitted'
 if state(name) not in ('absent','inactive','failed'):
  subprocess.run(['systemctl','stop',units[name]],check=True,timeout=40)
 out={'stopped':name}
elif action in ('final','prune'):
 def verify():
  states={n:state(n) for n in units};inventory=live()
  assert all(v in ('absent','inactive','failed') for v in states.values()), 'unit still active'
  assert not inventory['mounts'] and not inventory['processes'], 'owned fixture still live'
  return dict(units=states,live=inventory)
 out=collect(r,source,units,verify) if action=='final' else prune(r,source,units,name,verify)
else:raise ValueError(action)
print(json.dumps(out))
'''


def validate(manifest):
    identity = manifest['identity']
    if not re.fullmatch(r'mac-continuous-[A-Za-z0-9-]+', identity):
        raise ValueError('invalid continuous identity')
    if manifest['remote_root'] != '/data1/efs/evidence/' + identity:
        raise ValueError('root/identity mismatch')
    prefix = identity.replace('mac-continuous-', 'efs-continuous-', 1)
    expected = {h: {n: prefix+'-'+n+'.service' for n in NAMES[h]} for h in HOSTS}
    if manifest.get('units') != expected:
        raise ValueError('unit ownership manifest mismatch')


class Remote:
    def __init__(self, manifest):
        self.manifest = manifest

    def __call__(self, host, action, name=None):
        # JSON is a Python literal via repr, not shell interpolation.
        payload = json.dumps([self.manifest, host, action, name]) + '\n'
        script = (Path(__file__).with_name('fixture_archive.py').read_text() + '\n' +
                  'import io,sys\nsys.stdin=io.StringIO('+repr(payload)+')\n' + REMOTE)
        p = subprocess.run(['ssh', '-o', 'ConnectTimeout=6', '-o', 'ServerAliveInterval=5',
                            '-o', 'ServerAliveCountMax=1', host, 'sudo -n python3 -'],
                           input=script, text=True, capture_output=True, check=True, timeout=55)
        return json.loads(p.stdout)


def step(directory, backend=None, gate=admission_gate):
    directory = Path(directory)
    manifest = json.loads((directory/'run.json').read_text())
    validate(manifest)
    backend = backend or Remote(manifest)
    failed = None
    if (directory/'startup.json').exists():
        candidate = json.loads((directory/'startup.json').read_text())
        if candidate.get('state') == 'FAILED_DRAIN_REQUIRED':
            if candidate.get('source') != manifest['source'] or candidate.get('remote_root') != manifest['remote_root']:
                raise ValueError('foreign failed startup receipt')
            attempted = candidate.get('attempted')
            if not isinstance(attempted,list) or any(not isinstance(a,list) or len(a)!=2 or
                    not all(isinstance(v,str) for v in a) or
                    a[0] not in NAMES or a[1] not in NAMES[a[0]] for a in attempted):
                raise ValueError('invalid startup attempt inventory')
            failed = attempted
    with (directory/'shutdown.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = dict(source=manifest['source'], remote_root=manifest['remote_root'],
                       time=time.time(), state='WAIT_ADMISSION', fixture_closed=False)
        def finish(state):
            receipt['state'] = state
            atomic(directory/'shutdown.json', receipt)
            return receipt
        try:
            if failed == []:
                # No service command was issued. Complete only missing manifests
                # after independent remote proof of absence; never start anything.
                for h in HOSTS:backend(h,'recover-unstarted-manifest')
            if gate(directory)['state'] != 'READY':
                return finish('WAIT_ADMISSION')
            snapshots = {h: backend(h, 'inspect') for h in HOSTS}
            receipt['hosts'] = snapshots
            def never_started(host,name,body):
                return (failed is not None and [host,name] not in failed and
                        snapshots[host]['units'][name]=='absent' and body is None)
            receipt['not_started'] = [[h,n] for h,n in
                [('efs1','workload'),('efs2','workload'),('efs1','coverage')]
                if never_started(h,n,snapshots[h][n])]
            # Terminal outcomes alone do not prove process exit; require both.
            for h in HOSTS[:2]:
                snap = snapshots[h]
                if never_started(h,'workload',snap['workload']):continue
                if (snap['workload'] or {}).get('status') not in ('STOPPED', 'STOPPED_WITH_ISSUES'):
                    return finish('WAIT_WORKLOAD_DRAIN')
                if snap['units']['workload'] not in ('inactive', 'failed', 'absent'):
                    return finish('WAIT_WORKLOAD_EXIT')
            cov = snapshots['efs1']
            if cov['units']['coverage'] not in ('inactive', 'failed', 'absent'):
                return finish('WAIT_COVERAGE_EXIT')
            # A halted suite is retained as an issue, never relabelled PASS.
            cstate = (cov['coverage'] or {}).get('state', '')
            if cstate != 'DRAINED' and not cstate.startswith('HALTED_') and not never_started('efs1','coverage',cov['coverage']):
                return finish('WAIT_COVERAGE_RECEIPT')
            for h in HOSTS[:2]:
                for name in ('a', 'b'):
                    backend(h, 'unmount', name)
            for h in HOSTS[:2]:
                snap = backend(h, 'inspect')
                if any(snap['units'][n] not in ('inactive', 'failed', 'absent') for n in ('client-a', 'client-b')):
                    return finish('WAIT_CLIENT_EXIT')
            for h in HOSTS:
                backend(h, 'stop', 'node')
            receipt['hosts'] = {h: backend(h, 'final') for h in HOSTS}
            for host_receipt in receipt['hosts'].values():
                if (host_receipt.get('closed') is not True or
                    host_receipt.get('source') != manifest['source'] or
                    host_receipt.get('remote_root') != manifest['remote_root']):
                    raise ValueError('invalid final closure receipt')
            receipt['fixture_closed'] = True
            return finish('CLOSED')
        except Exception as exc:
            receipt['error'] = str(exc)[:500]
            finish('ERROR')
            raise


def prune_closed(directory, backend=None):
    directory = Path(directory)
    manifest = json.loads((directory/'run.json').read_text())
    validate(manifest)
    backend = backend or Remote(manifest)
    with (directory/'shutdown.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        final = json.loads((directory/'shutdown.json').read_text())
        if (final.get('fixture_closed') is not True or final.get('state') != 'CLOSED' or
            final.get('source') != manifest['source'] or
            final.get('remote_root') != manifest['remote_root'] or
            set(final.get('hosts', {})) != set(HOSTS)):
            raise ValueError('complete matching all-host closure receipt required')
        result = dict(source=manifest['source'], remote_root=manifest['remote_root'],
                      state='PRUNING', hosts={})
        atomic(directory/'prune.json',result)
        try:
            for host in HOSTS:
                answer = backend(host,'prune',final['hosts'][host])
                if (answer.get('pruned') is not True or answer.get('source') != manifest['source'] or
                    answer.get('remote_root') != manifest['remote_root']):
                    raise ValueError('invalid pruning receipt')
                result['hosts'][host] = answer
                atomic(directory/'prune.json',result)
            result['state'] = 'PRUNED'
        except Exception as exc:
            result.update(state='ERROR',error=str(exc)[:500])
            atomic(directory/'prune.json',result)
            raise
        atomic(directory/'prune.json',result)
        return result


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[2] == '--prune':
        print(json.dumps(prune_closed(sys.argv[1])))
    elif len(sys.argv) == 2:
        print(json.dumps(step(sys.argv[1])))
    else:
        raise SystemExit('usage: close_continuous.py LOCAL_RUN [--prune]')
