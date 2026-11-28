"""Qualification-only strace setup; never used by the ordinary launcher.
The trusted prelaunch controller owns root configuration and frozen manifests.
"""
import json,os,select,time,hashlib
from pathlib import Path
from external_inputs import TRACE,verify
from linux_backend import process_identity
from readiness import check

def config(path,root,helper):
    path=Path(path);st=path.stat(follow_symlinks=False)
    check(st.st_uid==0 and not st.st_mode&0o022,'root trace config required')
    raw=path.read_bytes();row=json.loads(raw);check(row['root']==str(root) and row['helper']==str(helper),'trace config binding')
    check(row['phase'] in ('discovery','verify'),'trace phase')
    check(row['backend'] in ('ptrace','kernel'),'qualification input observer')
    if row['backend']=='ptrace':check(row['initial_fds_proved'] is True,'prelaunch descriptor proof')
    verify(row['external_manifest'])
    row['config_sha256']=hashlib.sha256(raw).hexdigest()
    return row

def service_argv(args,control,uid):
    trace=control/'service-trace';trace.mkdir(mode=0o700);os.chown(trace,uid,uid)
    index=args.index('python3') if 'python3' in args else next(i for i,a in enumerate(args) if a.endswith('/python3.13') or a.endswith('/python3'))
    return args[:index]+['/usr/bin/strace','-D','-ff','-yy','-s65536','-e','trace='+TRACE,'-o',str(trace/'trace')]+args[index:]

def move_tracer(pid,nonce):
    deadline=time.monotonic()+3
    while True:
        status=dict(line.split(':',1) for line in Path('/proc',str(pid),'status').read_text().splitlines())
        tracer=int(status['TracerPid'])
        if tracer:break
        check(time.monotonic()<deadline,'service tracer startup deadline');time.sleep(.01)
    identity=process_identity(Path('/proc'),tracer);pidfd=os.pidfd_open(tracer)
    try:
        original=Path('/proc',str(tracer),'cgroup').read_text().strip()
        target=Path('/proc/self/cgroup').read_text().strip()
        check(original.endswith('/efs-diag-'+nonce+'.service'),'tracer outside admitted service')
        check(target.startswith('0::/system.slice/efs-qual-parent-'+nonce+'.service'),'observer cgroup binding')
        check(not select.select([pidfd],[],[],0)[0],'tracer exited')
        Path('/sys/fs/cgroup',target[3:].lstrip('/'),'cgroup.procs').write_text(str(tracer))
        check(Path('/proc',str(tracer),'cgroup').read_text().strip()==target and identity==process_identity(Path('/proc'),tracer),'tracer moved/replaced')
        check(int(dict(line.split(':',1) for line in Path('/proc',str(pid),'status').read_text().splitlines())['TracerPid'])==tracer,'tracee tracer changed')
        return dict(tracee=pid,tracer=identity,from_cgroup=original,to_cgroup=target)
    finally:os.close(pidfd)
