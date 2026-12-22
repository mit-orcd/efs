#!/usr/bin/env python3
"""Execute the actual client stop script with isolated command mocks."""
from pathlib import Path
import os,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='efs-client-stop-') as directory:
    task=Path(directory);(task/'scripts').mkdir();(task/'bin').mkdir()
    # K452: the script reads the mount table only (no mountpoint(1): that call waits on a leaderless mount).
    sh=(root/'scripts/client.sh').read_text();assert ' /proc/mounts' in sh
    (task/'scripts/client.sh').write_text(sh.replace(' /proc/mounts',' "$STOP_MOUNTS"'))
    # `has` prints the proven controller (PID STARTTIME); retire gets it back.
    (task/'scripts/client_processes.py').write_text("import os,sys\nprint('PROCESS:'+' '.join(sys.argv[1:]),file=open(os.environ['STOP_LOG'],'a'))\nrc=int(os.environ.get('RETIRE_RC','0')) if sys.argv[1]=='retire' else int(os.environ.get('PROCESS_RC','1'))\nretired=os.environ['STOP_LOG']+'.retired'\nif sys.argv[1]=='retire' and rc==0: open(retired,'w').close()\nif sys.argv[1]=='has' and os.path.exists(retired): rc=int(os.environ.get('REMAIN_RC','1'))\nif sys.argv[1]=='has' and rc==0: print('4242 77')\nsys.exit(rc)\n")
    scripts={
      'efs-fuse':'''#!/bin/bash
echo "CONTROL:$*" >> "$STOP_LOG"
[ "$1" = --resume ] && exit 0
exit "${CONTROL_RC:-0}"
''',
      'fusermount3':'''#!/bin/bash
echo "UNMOUNT:$*" >> "$STOP_LOG"
[ "${FAIL_UNMOUNT:-0}" = 1 ] && exit 1
[ "${FAIL_NORMAL:-0}" = 1 ] && [ "$1" = -u ] && exit 1
echo 0 > "$STOP_STATE"; : > "$STOP_MOUNTS"
''',
      'umount':'''#!/bin/bash
echo "UMOUNT:$*" >> "$STOP_LOG"
[ "${FAIL_UNMOUNT:-0}" = 1 ] && exit 1
[ "${FAIL_NORMAL:-0}" = 1 ] && [ "$1" != -l ] && exit 1
echo 0 > "$STOP_STATE"; : > "$STOP_MOUNTS"
''',
    }
    for name,text in scripts.items():
        p=task/name if name=='efs-fuse' else task/'bin'/name
        p.write_text(text);p.chmod(0o755)
    def run(force=False,mount='/efs-test-mount',**settings):
        (task/'log.retired').unlink(missing_ok=True)
        state=task/'state';log=task/'log';mounted=settings.pop('MOUNTED',1);listed=settings.pop('LISTED',mount);state.write_text(str(mounted)+'\n');log.write_text('')
        # As the kernel writes it: a space in the mount point is \040.
        (task/'mounts').write_text('efs '+listed.replace(' ','\\040')+' fuse.efs rw 0 0\n' if mounted else '')
        env=dict(os.environ,PATH=str(task/'bin')+':'+os.environ['PATH'],STOP_STATE=str(state),STOP_LOG=str(log),STOP_MOUNTS=str(task/'mounts'),**{k:str(v) for k,v in settings.items()})
        r=subprocess.run(['bash',str(task/'scripts/client.sh'),'stop']+(['--force-discard'] if force else [])+[mount],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        run.output = r.stdout + r.stderr
        return r.returncode,log.read_text(),state.read_text().strip()
    rc,log,state=run();assert rc==0 and state=='0' and 'CONTROL:--stop /efs-test-mount\n' in log
    rc,log,state=run(mount='/efs test mount');assert rc==0 and state=='0' and 'UNMOUNT:-u /efs test mount\n' in log
    # K452: links to the mounted path (absolute, then relative through it) stop and unmount the target; a loop fails.
    target=os.path.join(os.path.realpath(task),'real mnt')
    (task/'link').symlink_to(target);(task/'link2').symlink_to('link');(task/'loop').symlink_to('loop')
    for name in ('link','link2'):
        rc,log,state=run(mount=str(task/name),LISTED=target)
        assert rc==0 and state=='0' and f'CONTROL:--stop {target}\n' in log and f'UNMOUNT:-u {target}\n' in log,(log,run.output)
    rc,log,state=run(mount=str(task/'loop'),LISTED=target)
    assert rc!=0 and 'UNMOUNT:' not in log and 'symbolic links' in run.output,(rc,run.output)
    for failure in (1,3):
        rc,log,state=run(CONTROL_RC=failure)
        assert rc!=0 and state=='1' and 'UNMOUNT:' not in log and 'UMOUNT:' not in log
    rc,log,state=run(FAIL_UNMOUNT=1)
    assert rc!=0 and state=='1' and '-uz' not in log and 'UMOUNT:-l' not in log and 'CONTROL:--resume' in log
    rc,log,state=run(True,CONTROL_RC=1)
    assert rc!=0 and state=='1' and 'UNMOUNT:' not in log
    rc,log,state=run(True,MOUNTED=0,PROCESS_RC=0,CONTROL_RC=1)
    assert rc==1 and 'CONTROL:--resume' not in log
    assert 'force cannot discard' in run.output and 'SIGTERM' in run.output
    assert 'use --force-discard explicitly' not in run.output
    rc,log,state=run(True,CONTROL_RC=3,FAIL_NORMAL=1)
    assert rc==0 and state=='0' and '--force-discard' in log and 'UNMOUNT:-uz' in log
    rc,log,state=run(MOUNTED=0,PROCESS_RC=0)
    assert rc==0 and 'CONTROL:--stop' in log and 'PROCESS:retire /efs-test-mount 4242 77\n' in log
    rc,log,state=run(MOUNTED=0,PROCESS_RC=0,CONTROL_RC=1)
    assert rc!=0 and 'PROCESS:retire' not in log and 'UNMOUNT:' not in log
    rc,log,state=run(True,MOUNTED=0,PROCESS_RC=0,CONTROL_RC=3)
    assert rc!=0 and 'UNMOUNT:' not in log
    rc,log,state=run(MOUNTED=0,PROCESS_RC=0,REMAIN_RC=0)
    assert rc!=0 and 'PROCESS:retire' in log
    rc,log,state=run(PROCESS_RC=2)
    assert rc!=0 and 'CONTROL:--stop' not in log and 'UNMOUNT:' not in log
    rc,log,state=run(MOUNTED=0,PROCESS_RC=0,RETIRE_RC=2)
    assert rc!=0 and 'PROCESS:retire' in log
    # K157: after a retire the mount lock must be free; a holder the process check cannot see (a recorder, an inheritor of descriptor 9) fails the stop.
    import fcntl
    held=task/'.efs-held.lock'
    with open(held,'w') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        rc,log,state=run(MOUNTED=0,PROCESS_RC=0,mount=str(task/'held'))
        assert rc!=0 and 'PROCESS:retire' in log
    rc,log,state=run(MOUNTED=0,PROCESS_RC=0,mount=str(task/'held'))
    assert rc==0, 'a free lock must not fail the stop'
    print('client stop: preflight refusal, no implicit lazy detach, resume and explicit force PASS')
