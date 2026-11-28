"""K197 native Linux/rxe regression: fresh daemonized/foreground mounts.

Run from a clean, built repository on an exclusively reserved host:
  python3 scripts/evidence/k197/startup_modes.py --root "$HOME/efs-t1/startup" \
      --candidate COMMIT --rdma-dev rxe0 --rdma-ip ADDRESS --port-base 18640

Exit 1 if any mount or create/write/fsync/read/unlink fails. Exit 0 requires
four passing arms, every member/client transport-rdma line, and clean teardown.
Raw logs and fixture stores remain under --root for evidence collection;
prune stores after collecting text logs. Software RDMA timings are functional.
"""
import argparse
import datetime
import importlib.util
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--candidate', required=True)
parser.add_argument('--rdma-dev', required=True)
parser.add_argument('--rdma-ip', required=True)
parser.add_argument('--port-base', type=int, required=True)
cli = parser.parse_args()
SHA = cli.candidate
src = Path(__file__).resolve().parents[3]
root = cli.root.resolve()
assert not root.exists(), 'use a fresh task-owned root'
root.mkdir(parents=True)
(root / 'tmp').mkdir()
assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=src, text=True).strip() == SHA
assert not subprocess.check_output(['git', 'diff', '--name-only', 'HEAD'], cwd=src, text=True).strip()
for key in list(os.environ):
    if key.startswith(('EFS_','LD_PRELOAD')):del os.environ[key]
os.environ['TMPDIR']=str(root/'tmp')
os.chdir(src)
sys.path.insert(0,str(src/'scripts'))
spec=importlib.util.spec_from_file_location('qualify',src/'scripts/qualify.py')
q=importlib.util.module_from_spec(spec);sys.modules[spec.name]=q;spec.loader.exec_module(q)

class Fixture(q.Loopback):
    def mount(self,m):
        # Keep Loopback.start's exact daemon launch/readiness sequence; the
        # single controlled mount is launched separately below in both arms.
        m.mkdir(parents=True,exist_ok=True)
        return subprocess.CompletedProcess([],0,'','')

def mounted(path):
    return any(line.split()[4]==str(path) for line in Path('/proc/self/mountinfo').read_text().splitlines())

def no_refs(path):
    refs=[]
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
        for item in [proc/'cwd',proc/'exe']+list((proc/'fd').glob('*')):
            try:target=os.readlink(item)
            except OSError:continue
            if target==str(path) or target.startswith(str(path)+'/'):refs.append([str(item),target])
    return refs

out=root/'comparison'
out.mkdir()
args=argparse.Namespace(loopback=3,loopback_quota='4G',candidate=SHA,
    port_base=cli.port_base,plan=False,rdma_dev=cli.rdma_dev,rdma_ip=cli.rdma_ip)
(out/'method.json').write_text(json.dumps(dict(source=SHA,host=socket.gethostname(),modes=['daemonized','foreground','daemonized','foreground'],fixture_args=vars(args),mount_deadline=120,io_deadline=120,notes='Native K197 regression, not soak acceptance. Fresh fixture per arm; constant paths/endpoints/environment. Existing Loopback daemon startup and cleanup.'),indent=2)+'\n')
rows = []
for ordinal,foreground in enumerate((False,True,False,True),1):
    mode='foreground' if foreground else 'daemonized'
    dest=out/('%02d-%s'%(ordinal,mode));dest.mkdir()
    work=root/'comparison-work';assert not work.exists()
    loop=Fixture(args,work)
    p=None;pidfd=None;mountfd=None
    row=dict(mode=mode,source=SHA,started=datetime.datetime.now(datetime.timezone.utc).isoformat(),host=socket.gethostname())
    start=time.monotonic()
    try:
        loop.env['EFS_FUSE_LOG'] = str(dest/'client.log')
        loop.start()
        m=loop.mounts[0]
        cmd=['scripts/client.sh',loop.addrs[0],str(m)]+(['-f'] if foreground else [])
        row['command']=cmd
        row['environment']={k:v for k,v in loop.env.items() if k.startswith('EFS_') or k=='TMPDIR'}
        # Mount table changes and launcher exit are kernel events; no polling sleep.
        mountfd=os.open('/proc/self/mounts',os.O_RDONLY)
        poll=select.poll();poll.register(mountfd,select.POLLPRI|select.POLLERR)
        with (dest/'launcher.log').open('w') as f:
            p=subprocess.Popen(cmd,cwd=src,env=loop.env,stdout=f,stderr=subprocess.STDOUT)
            row['launcher_pid']=p.pid
            pidfd=os.pidfd_open(p.pid);poll.register(pidfd,select.POLLIN)
            deadline=time.monotonic()+120
            while not mounted(m) and p.poll() is None:
                left=deadline-time.monotonic()
                if left<=0:break
                events=poll.poll(max(1,int(left*1000)))
                for fd,_ in events:
                    if fd==mountfd:os.lseek(mountfd,0,os.SEEK_SET);os.read(mountfd,1024*1024)
            row['mounted']=mounted(m)
            row['launcher_rc_before_stop']=p.poll()
            if row['mounted']:
                check = subprocess.run([sys.executable, '-c',
                    'import os, pathlib, sys; p=pathlib.Path(sys.argv[1])/"k197.bin"; '
                    'data=bytes(range(256))*16384; '
                    'f=p.open("wb"); assert f.write(data)==len(data); '
                    'f.flush(); os.fsync(f.fileno()); f.close(); '
                    'assert p.read_bytes()==data; p.unlink(); assert not p.exists()',
                    str(m)], capture_output=True, text=True, timeout=120)
                (dest/'io.log').write_text(check.stdout+check.stderr)
                row['io_rc']=check.returncode
                row['startup']='PASS' if check.returncode==0 else 'FAIL'
            else:row['startup']='FAIL'
            row['startup_seconds']=round(time.monotonic()-start,3)
    except Exception as exc:
        row['startup']='ERROR';row['error']=repr(exc)
    finally:
        if pidfd is not None:os.close(pidfd)
        if mountfd is not None:os.close(mountfd)
        # Same existing qualifier teardown in both modes. Stop only this fixture.
        loop.teardown()
        if p is not None:
            try:row['launcher_final_rc']=p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                row['cleanup_error']='launcher did not exit after fixture teardown'
        row['remaining_mounts']=[str(m) for m in loop.mounts if mounted(m)]
        row['remaining_work_refs']=no_refs(work)
        proofs = {}
        for path in sorted((work/'loopback').glob('efsd-n*.log')):
            proofs[path.name] = [line for line in path.read_text().splitlines() if ': transport rdma: rdma on ' + cli.rdma_dev + ' ' in line]
        client_log = dest/'client.log'
        proofs['client'] = [line for line in (client_log.read_text().splitlines() if client_log.exists() else []) if ': transport rdma: rdma on ' + cli.rdma_dev + ' ' in line]
        row['transport_proof'] = proofs
        if row.get('startup') == 'PASS' and row.get('launcher_final_rc') != 0:
            row['startup'] = 'FAIL'
        if len(proofs) != 4 or not all(proofs.values()):
            row['startup'] = 'FAIL'
        rows.append(row)
        row['seconds']=round(time.monotonic()-start,3)
        (dest/'result.json').write_text(json.dumps(row,indent=2)+'\n')
        print(json.dumps(row),flush=True)
        if row['remaining_mounts'] or row['remaining_work_refs'] or row.get('cleanup_error'):
            raise RuntimeError('Owned fixture remains; preserve and inspect exact PIDs before continuation')
        if work.exists():work.rename(dest/'fixture')
(out/'done').write_text('native regression complete; not live soak acceptance\n')
raise SystemExit(0 if all(row['startup'] == 'PASS' for row in rows) else 1)
