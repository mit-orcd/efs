#!/usr/bin/env python3
"""Mount/control-owner proof on synthetic /proc fixtures, then actual Linux
process discovery and endpoint-owner retirement checks."""
import fcntl
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from contextlib import nullcontext
root=Path(__file__).resolve().parents[1]
script=root/'scripts/client_processes.py'
spec=importlib.util.spec_from_file_location('clients',script)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
m.NATURAL_RETIRE_S=2  # the refusal cases wait out the full bound; keep it short
m.STALL_S=3

def refused(text,call,*args,**kw):
    try: call(*args,**kw)
    except RuntimeError as exc:
        assert text in str(exc),(text,str(exc));return
    raise AssertionError(f'expected refusal: {text}')

assert m.canonical('/a/../../b/./c//')=='/b/c' and m.canonical('x/../y','/m')=='/m/y'
assert m.endpoint('/mnt/a/../efs')==m.endpoint('/mnt/efs')
# DI: the endpoint follows TMPDIR exactly as efs_tmpdir() does in efs-fuse.
saved=os.environ.get('TMPDIR')
for value,want in (('/var/di-tmp//','/var/di-tmp/efs-control-'),('','/tmp/efs-control-')):
    os.environ['TMPDIR']=value;assert m.endpoint('/mnt/efs').startswith(want),value
if saved is None: os.environ.pop('TMPDIR')
else: os.environ['TMPDIR']=saved
# K177: a detached daemon with no socket waits on a pipe, not a timed sleep.
# Exercise the actual shell tool: neither normal nor force may return success.
if sys.platform.startswith('linux'):
    with tempfile.TemporaryDirectory(prefix='efs-detached-stop-') as directory:
        target = str(Path(directory)/'mount')
        Path(target).mkdir()
        child = subprocess.Popen([sys.executable, '-c',
            'import ctypes,sys; ctypes.CDLL(None).prctl(15,b"efs-fuse",0,0,0); '
            'print("READY",flush=True); sys.stdin.buffer.read()', target],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            assert child.stdout.readline().strip() == 'READY'
            for flags in ([], ['--force-discard']):
                result = subprocess.run(['bash', str(root/'scripts/client.sh'), 'stop', *flags, target],
                                        capture_output=True, text=True, timeout=10)
                assert result.returncode != 0, (flags, result.stdout, result.stderr)
                assert child.poll() is None
                assert str(child.pid) in result.stderr, result.stderr
        finally:
            child.stdin.close()
            child.wait(timeout=5)
    print('client processes: detached stop shell refusal PASS')

ME,OTHER=1000,2000
with tempfile.TemporaryDirectory(prefix='efs-processes-') as directory:
    proc=Path(directory)/'proc';tmp=str(Path(directory)/'tmp')
    (proc/'self').mkdir(parents=True);(proc/'net').mkdir();os.mkdir(tmp)
    (proc/'stat').write_text('btime 1\n')
    mountinfo=[];unix=[];owners={}
    def mount(path,uid,fstype='fuse.efs-fuse',device='0:52'):
        mountinfo.append(f'{len(mountinfo)+30} 1 {device} / {path.replace(" ",chr(92)+"040")} rw,nosuid - {fstype} efs rw,user_id={uid},group_id={uid}')
        (proc/'self/mountinfo').write_text('\n'.join(mountinfo)+'\n')
    def listen(path,inode,uid=ME):
        unix.append(f'0000: 00000002 00000000 00010000 0001 01 {inode} {m.endpoint(path,tmp)}')
        (proc/'net/unix').write_text('Num RefCount Protocol Flags Type St Inode Path\n'+'\n'.join(unix)+'\n')
        owners[m.endpoint(path,tmp)]=uid
    def unlisten(*inodes):
        unix[:]=[l for l in unix if l.split()[6] not in map(str,inodes)]
        (proc/'net/unix').write_text('Num RefCount Protocol Flags Type St Inode Path\n'+'\n'.join(unix)+'\n')
    def process(pid,uid,fds=(),argv=b'',cwd='/',comm='efs-fuse',state='S'):
        p=proc/str(pid);p.mkdir();(p/'fd').mkdir()
        (p/'comm').write_text(comm+'\n');(p/'status').write_text(f'Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n')
        (p/'stat').write_text(f'{pid} ({comm}) '+' '.join([state]+['0']*18+['99']))
        (p/'cmdline').write_bytes(argv);os.symlink(cwd,p/'cwd')
        for n,target in enumerate(fds): os.symlink(target,p/'fd'/str(n))
    (proc/'net/unix').write_text('Num RefCount Protocol Flags Type St Inode Path\n')
    # Foreign processes may be filtered by status only: argv, cwd and
    # descriptors of another uid are never read.
    foreign=set()
    real_readlink,real_iterdir,real_bytes,real_text=os.readlink,Path.iterdir,Path.read_bytes,Path.read_text
    def guard(path):
        parts=Path(path).relative_to(proc).parts if str(path).startswith(str(proc)) else ()
        if len(parts)>1 and parts[0] in foreign and parts[1] not in ('status',):
            raise AssertionError(f'foreign process inspected: {path}')
    guarded=[patch.object(os,'readlink',lambda p,*a,**k:(guard(p),real_readlink(p,*a,**k))[1]),
             patch.object(Path,'iterdir',lambda p:(guard(p),real_iterdir(p))[1]),
             patch.object(Path,'read_bytes',lambda p:(guard(p),real_bytes(p))[1]),
             patch.object(Path,'read_text',lambda p,*a,**k:(guard(p),real_text(p,*a,**k))[1]),
             patch.object(m,'socket_owner',lambda path:owners.get(path))]
    for g in guarded: g.start()
    run=lambda target:m.controller(target,proc,tmp,ME)
    # Own client on the target: found.
    mount('/mnt/own',ME);listen('/mnt/own',11)
    process(100,ME,['socket:[11]','/dev/fuse','/dev/null'])
    assert run('/mnt/own')==(100,'99') and run('/mnt/x/../own')==(100,'99')
    # Foreign client with a relative argv on an unrelated mount: ignored
    # without reading its cwd (the guard would raise).
    mount('/data1/efs/live/mnt',OTHER,device='0:60');listen('/data1/efs/live/mnt',21,OTHER)
    process(200,OTHER,['socket:[21]','/dev/fuse'],b'./efs-fuse\x00127.0.0.1:17432\x00fs\x00/data1/efs/live/mnt\x00',cwd='/data1/efs/live');foreign.add('200')
    assert run('/mnt/own')==(100,'99')
    assert m.clients(proc,tmp,ME)==[(100,'/mnt/own','99')]
    # Foreign client on the same target: refused.
    refused('mounted by uid 2000',run,'/data1/efs/live/mnt')
    # Detached foreign client on the same target (no mount left): its
    # endpoint names the owner; refused.
    listen('/mnt/gone',31,OTHER);process(201,OTHER,['socket:[31]','/dev/fuse']);foreign.add('201')
    refused('belongs to uid 2000',run,'/mnt/gone')
    # An endpoint held by nothing this user can inspect: refused.
    listen('/mnt/hidden',41,None);process(202,OTHER,['socket:[41]','/dev/fuse']);foreign.add('202')
    refused('held by no process',run,'/mnt/hidden')
    # Stale mount with no controller: no client.
    mount('/mnt/stale',ME,device='0:53')
    assert run('/mnt/stale') is None and run('/mnt/never') is None
    # Two candidate controllers: refused.
    mount('/mnt/two',ME,device='0:54');listen('/mnt/two',51)
    process(101,ME,['socket:[51]','/dev/fuse']);process(103,ME,['socket:[51]','/dev/fuse'])
    refused('ownership ambiguous',run,'/mnt/two')
    refused('ownership ambiguous',m.clients,proc,tmp,ME)
    mountinfo.pop();(proc/'self/mountinfo').write_text('\n'.join(mountinfo)+'\n')
    refused('ownership ambiguous',run,'/mnt/two')  # detached: still refused
    unlisten(51)
    # Endpoint held without a FUSE connection, or by another program: refused.
    mount('/mnt/nofuse',ME,device='0:55');listen('/mnt/nofuse',61)
    process(104,ME,['socket:[61]'])
    refused('without a FUSE connection',run,'/mnt/nofuse')
    # Teardown closes /dev/fuse before destroy ends, retaining its endpoint.
    (proc/'104/cmdline').write_bytes(b'./efs-fuse\x00seed:1\x00/mnt/nofuse\x00')
    record_path = Path(m.stop_record_path('/mnt/nofuse',tmp))
    record_path.write_text('pid=104 phase=detached step=0 total=0 rc=0 reason=-\n')
    with patch.object(m,'euid',lambda *_:os.getuid()):
        # The synthetic uid filter remains explicit; only record uid is real.
        with patch.object(m,'owned_processes',lambda *_:iter([104])):
            assert run('/mnt/nofuse')==(104,'99')
    with patch.object(m,'euid',side_effect=FileNotFoundError), patch.object(m,'owned_processes',lambda *_:iter([104])):
        assert run('/mnt/nofuse') is None
    # The endpoint closed and the record went (nobody asked for a verdict) after the descriptors were read:
    # the verdict follows the closed endpoint, so a client still alive is still found and never refused.
    record_path.unlink()
    snapshot=m.descriptors
    def closes_after_snapshot(p,pid):
        links=snapshot(p,pid)
        if pid==104: unlisten(61)
        return links
    with patch.object(m,'descriptors',closes_after_snapshot), patch.object(m,'euid',lambda *_:ME), patch.object(m,'owned_processes',lambda *_:iter([104])):
        assert run('/mnt/nofuse')==(104,'99')
    listen('/mnt/nofuse',61)
    record_path.write_text('pid=104 phase=detached step=0 total=0 rc=0 reason=-\n')
    # A record alone cannot identify a reused PID or a completed client.
    unlisten(61)
    (proc/'104/cmdline').write_bytes(b'')
    with patch.object(m,'euid',lambda *_:os.getuid()), patch.object(m,'owned_processes',lambda *_:iter([104])):
        for phase in ('done','failed'):
            record_path.write_text(f'pid=104 phase={phase} step=0 total=0 rc=0 reason=-\n')
            assert m.detached_candidates('/mnt/nofuse',proc,ME,tmp) is None
        record_path.write_text('pid=104 phase=detached step=0 total=0 rc=0 reason=-\n')
        os.utime(record_path,(0,0))
        assert m.detached_candidates('/mnt/nofuse',proc,ME,tmp) is None
    record_path.unlink()
    mount('/mnt/impostor',ME,device='0:56');listen('/mnt/impostor',71)
    process(105,ME,['socket:[71]','/dev/fuse'],comm='python3')
    refused('without a FUSE connection',run,'/mnt/impostor')
    # Stacked efs-fuse mounts on one path: refused.
    mount('/mnt/own',ME,device='0:57')
    refused('stacked',run,'/mnt/own')
    for _ in range(3): mountinfo.pop()
    (proc/'self/mountinfo').write_text('\n'.join(mountinfo)+'\n');unlisten(61,71)
    # Detached own clients are named only by an argv entry whose endpoint
    # matches the one they hold, wrapped (memcheck) or relative.
    listen('/mnt/det',81)
    process(106,ME,['socket:[81]','/dev/fuse'],b'/usr/libexec/valgrind/memcheck-amd64-linux\x00--log-file=/tmp/c.vg\x00./efs-fuse\x00seed:1\x00det\x00-f\x00',cwd='/mnt')
    assert (106,'/mnt/det','99') in m.clients(proc,tmp,ME)
    (proc/'106/cmdline').write_bytes(b'./efs-fuse\x00seed:1\x00elsewhere\x00')
    refused('cannot name',m.clients,proc,tmp,ME)
    unlisten(81)
    assert m.clients(proc,tmp,ME)==[(100,'/mnt/own','99')]
    # K177: no endpoint and no mount entry does not mean no live client.
    process(107,ME,['/dev/fuse'],b'./efs-fuse\x00seed:1\x00lost\x00-f\x00',cwd='/mnt')
    assert run('/mnt/lost')==(107,'99')
    (proc/'107/stat').write_text('107 (efs-fuse) '+' '.join(['Z']+['0']*18+['99']))
    assert run('/mnt/lost') is None
    for g in guarded[:4]: g.stop()
    # Root inspects every uid; a detached client's endpoint names its owner.
    assert m.controller('/mnt/gone',proc,tmp,0)==(201,'99')
    # Identity: PID reuse and zombies are not the drained process.
    assert m.alive(100,'99',proc) and not m.alive(100,'98',proc) and not m.alive(999,'99',proc)
    (proc/'100/stat').write_text('100 (efs-fuse) '+' '.join(['Z']+['0']*18+['99']))
    assert not m.alive(100,'99',proc)
    # K157: a zombie leader whose other threads still run holds the descriptors (the mount lock): still alive.
    (proc/'100/task/101').mkdir(parents=True)
    (proc/'100/task/101/stat').write_text('101 (efs-fuse) '+' '.join(['S']+['0']*18+['99']))
    assert m.alive(100,'99',proc)
    (proc/'100/task/101/stat').write_text('101 (efs-fuse) '+' '.join(['Z']+['0']*18+['99']))
    (proc/'100/task/100').mkdir();(proc/'100/task/100/stat').write_text('100 (efs-fuse) '+' '.join(['Z']+['0']*18+['99']))
    assert not m.alive(100,'99',proc)
    # A thread listed but gone before its stat is read (listed first) must not hide a thread that still runs.
    (proc/'100/task/101/stat').write_text('101 (efs-fuse) '+' '.join(['D']+['0']*18+['99']))
    (proc/'100/task/099').mkdir()
    listed=Path.iterdir
    def missing_first(path):
        if path==proc/'100/task': return iter([proc/'100/task/099',proc/'100/task/101'])  # readdir order is not ours to choose
        return listed(path)
    with patch.object(Path,'iterdir',missing_first): assert m.alive(100,'99',proc)
    (proc/'100/task/099').rmdir()
    (proc/'100/task/101/stat').unlink();(proc/'100/task/101').rmdir()
    assert not m.alive(100,'99',proc)
    guarded[4].stop()
print('client processes: synthetic mount/control-owner proof PASS')

if not sys.platform.startswith('linux'):
    print('NOTRUN: client processes: actual /proc checks need Linux');raise SystemExit(0)
# The real host: discovery must succeed for this user whatever other users'
# clients run here, and must refuse every efs-fuse mount of another uid.
listed=subprocess.run([sys.executable,str(script),'list'],capture_output=True,text=True)
assert listed.returncode==0,listed.stderr
for path,device,owner in m.mounts():
    if os.getuid()!=0 and owner!=os.getuid():
        refused(f'mounted by uid {owner}',m.controller,path)
        assert path not in listed.stdout.splitlines()
print(f'client processes: host discovery PASS ({len(m.mounts())} efs-fuse mounts visible)')
if not os.path.exists('/dev/fuse'):
    print('NOTRUN: client processes: /dev/fuse absent');raise SystemExit(0)
# Isolated synthetic daemon; never touch an actual cluster/client mount.
with tempfile.TemporaryDirectory(prefix='efs-process-owner-') as directory:
    mount=str(Path(directory)/'mount')
    endpoint=m.endpoint(mount)
    record=m.stop_record_path(mount)
    code='''import ctypes,os,signal,socket,sys,time
ctypes.CDLL(None).prctl(15,b"efs-fuse",0,0,0)
def stop_record(phase,step=0,reason="-",rc=0):
    tmp=sys.argv[4]+".tmp"
    open(tmp,"w").write(f"pid={os.getpid()} phase={phase} step={step} total=0 rc={rc} reason={reason}\\n")
    os.rename(tmp,sys.argv[4])
def finish(*_):
    stop_record("revoking",1);time.sleep(.3);stop_record("done");os._exit(0)
signal.signal(signal.SIGTERM,finish)
if sys.argv[3]!="nofuse": fuse=os.open("/dev/fuse",os.O_RDWR)
s=socket.socket(socket.AF_UNIX);s.bind(sys.argv[2]);s.listen(4)
stop_record("serving")
if sys.argv[3] in ("closing","progress","stall","failed","norecord","forever","threads"):
 s.close();os.unlink(sys.argv[2])
print("READY",flush=True)
mode=sys.argv[3]
if mode=="closing": time.sleep(.5);stop_record("done")
elif mode=="owned":
 # Deterministic post-unmount teardown: the ownership proof was valid, but
 # libfuse's SIGTERM handler has gone before the retire step can signal.
 while not os.path.exists(sys.argv[4]+".release"): time.sleep(.01)
 signal.signal(signal.SIGTERM,signal.SIG_DFL)
 s.close();os.unlink(sys.argv[2]);stop_record("revoking",1)
 open(sys.argv[4]+".teardown","w").close()
 time.sleep(.5);stop_record("done")
elif mode=="threads":
 # K157: the main thread (the thread-group leader) leaves first and becomes a zombie; another thread keeps
 # the descriptor table, and with it the mount lock, for another second.
 import fcntl,threading
 lk=open(sys.argv[4]+".lock","w");fcntl.flock(lk,fcntl.LOCK_EX)
 def hold(): time.sleep(1);stop_record("done");os._exit(0)
 threading.Thread(target=hold).start()
 stop_record("revoking",1)
 ctypes.CDLL(None).pthread_exit(None)
elif mode=="progress":
 for step in range(1,12): stop_record("revoking",step);time.sleep(.3)
 stop_record("done")
elif mode=="stall": stop_record("revoking",5);time.sleep(30)
elif mode=="failed": time.sleep(.3);stop_record("failed",reason="revoke rc=-6 phase=cleanup shard=12 touched=765",rc=1);sys.exit(1)
elif mode=="norecord": os.unlink(sys.argv[4]);time.sleep(.3)
elif mode=="forever":
 step=0
 while True: step+=1;stop_record("draining",step);time.sleep(.2)
else: time.sleep(30)
'''
    for case in ('owned','other','closing','threads','denied','nofuse','progress','stall','failed','norecord','forever'):
        for suffix in ('.release','.teardown'):
            Path(record+suffix).unlink(missing_ok=True)
        bound=endpoint+'.other' if case=='other' else endpoint
        process=subprocess.Popen([sys.executable,'-c',code,mount,bound,case,record],stdout=subprocess.PIPE,text=True)
        try:
            assert process.stdout.readline().strip()=='READY'
            stamp=m.stat_fields(Path('/proc'),process.pid)[19]
            original_iterdir=Path.iterdir
            def denied_fd(path):
                if path==Path(f'/proc/{process.pid}/fd'):raise PermissionError('simulated exit/access race')
                return original_iterdir(path)
            with patch.object(Path,'iterdir',denied_fd) if case=='denied' else nullcontext():
                if case=='owned':
                    assert m.controller(mount)==(process.pid,stamp)
                    assert (process.pid,mount,stamp) in m.clients()
                    original_controller=m.controller
                    def proven_before_teardown(*args,**kwargs):
                        proof=original_controller(*args,**kwargs)
                        assert proof==(process.pid,stamp)
                        Path(record+'.release').touch()
                        end=time.monotonic()+3
                        while not Path(record+'.teardown').exists():
                            assert time.monotonic()<end,'teardown did not start'
                            time.sleep(.01)
                        return proof
                    with patch.object(m,'controller',proven_before_teardown):
                        assert m.retire(mount,process.pid,stamp)['phase']=='done' 
                    assert process.wait(timeout=2)==0
                    assert not os.path.exists(record), 'retire removes the verdict it read (DI)'
                elif case=='closing':
                    assert m.controller(mount)==(process.pid,stamp)
                    m.retire(mount,process.pid,stamp)
                    assert process.wait(timeout=2)==0
                elif case=='threads':
                    assert m.controller(mount)==(process.pid,stamp)
                    assert m.retire(mount,process.pid,stamp)['phase']=='done'
                    with open(record+'.lock','a') as lock:
                        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)  # raises BlockingIOError: retire returned with the lock held
                    assert process.wait(timeout=2)==0
                elif case=='progress':
                    # 3.3 s of advancing steps outlasts a 1 s stall window.
                    started=time.monotonic()
                    assert m.retire(mount,process.pid,stamp,stall_s=1)['phase']=='done'
                    assert time.monotonic()-started>2.5 and process.wait(timeout=2)==0
                elif case=='stall':
                    refused('no progress for 1 s in phase revoking step 5',m.retire,mount,process.pid,stamp,stall_s=1)
                    assert process.poll() is None, 'a stalled client must not be killed'
                elif case=='failed':
                    refused('failed: revoke rc=-6 phase=cleanup shard=12 touched=765 (rc=1)',m.retire,mount,process.pid,stamp)
                    assert process.wait(timeout=2)==1
                elif case=='norecord':
                    refused('exited without a final stop record',m.retire,mount,process.pid,stamp)
                elif case=='forever':
                    refused('not finished after 2 s (phase draining',m.retire,mount,process.pid,stamp,stall_s=1,deadline_s=2)
                    assert process.poll() is None
                else:
                    if case=='other': assert m.controller(mount)==(process.pid,stamp)
                    else: refused('held by no process' if case=='denied' else 'without a FUSE connection',m.controller,mount)
                    try: m.retire(mount,process.pid,stamp)
                    except RuntimeError: pass
                    else: raise AssertionError('unproven endpoint ownership must not authorize retirement')
                    assert process.poll() is None
        finally:
            if process.poll() is None: process.terminate();process.wait()
            for path in (bound,record,record+'.release',record+'.teardown',record+'.lock'):
                try: os.unlink(path)
                except FileNotFoundError: pass
    # A record of another PID, or one that is not a regular file, is not this client's.
    Path(record).write_text('pid=1 phase=done step=0 total=0 rc=0 reason=-\n')
    assert m.stop_record(mount,2,os.getuid()) is None and m.stop_record(mount,1,os.getuid())['phase']=='done'
    assert m.stop_record(mount,1,os.getuid()+1) is None
    os.unlink(record);os.symlink('/dev/null',record)
    assert m.stop_record(mount,1,None) is None
    os.unlink(record)
print('client processes: endpoint-owner retirement and refusal, stop-record progress, stall, failure and deadline PASS')
