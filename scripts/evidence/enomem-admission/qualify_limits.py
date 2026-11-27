#!/usr/bin/env python3
"""Bounded real-kernel CPU/OOM controls inside an admitted nonce unit.

Kills only an intentionally over-limit child in this unit's client1 cgroup.
No EFS processes or preserved stores. Run with the same 3 GiB/200% envelope.
"""
import json,os,signal,sys,tempfile,time
from pathlib import Path
from artifacts import file_hash
from containment import PinnedRoot,Hierarchy
from linux_backend import LinuxCgroup,OwnedChild
from readiness import check


def main(nonce):
    cg=Path('/sys/fs/cgroup')/Path('/proc/self/cgroup').read_text().strip().removeprefix('0::').lstrip('/')
    fs=LinuxCgroup(cg,nonce);fs.mkdir('supervisor');fs.write('supervisor/cgroup.procs',str(os.getpid()))
    hierarchy=Hierarchy(fs,nonce,supervisor_precreated=True);hierarchy.create()
    def counters(name):return {k:int(v) for k,v in (line.split() for line in fs.read(name).splitlines())}
    result={};children=[]
    try:
        with tempfile.TemporaryDirectory(prefix='efs-limit-control-',dir='/var/tmp') as tmp,PinnedRoot(Path(tmp)) as cwd:
            log=os.open(Path(tmp)/'child.log',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            try:
                executable=str(Path(sys.executable).resolve());sha=file_hash(executable)
                def run(role,code,seconds=15):
                    child=OwnedChild(hierarchy,role,executable,sha,[executable,'-c',code],{},cwd,log)
                    children.append(child);end=time.monotonic()+seconds
                    while child.poll() is None:
                        check(time.monotonic()<end,'control child deadline');time.sleep(.05)
                    return child.poll()
                before=counters('client1/memory.events')
                rc=run('client1','x=bytearray(400*1024*1024); import time; time.sleep(10)')
                after=counters('client1/memory.events')
                check(rc==-signal.SIGKILL and after['oom_kill']>before['oom_kill'],'client memory limit did not kill child')
                result['memory']={'verdict':'PASS','exit':rc,'before':before,'after':after,'max':fs.read('client1/memory.max').strip(),'swap':fs.read('client1/memory.swap.max').strip()}
                before=counters('cpu.stat')
                code='import os,time\npids=[]\nfor i in range(4):\n p=os.fork()\n if p==0:\n  end=time.monotonic()+3\n  while time.monotonic()<end: pass\n  os._exit(0)\n pids.append(p)\nfor p in pids: os.waitpid(p,0)\n'
                check(run('build',code)==0,'CPU control child failed')
                after=counters('cpu.stat');check(after['nr_throttled']>before['nr_throttled'],'CPU quota did not throttle')
                result['cpu']={'verdict':'PASS','before':before,'after':after,'max':fs.read('cpu.max').strip()}
            finally:os.close(log)
    finally:
        for role in ('client1','build'):fs.write(role+'/cgroup.kill','1')
        for child in children:
            if child.poll() is None:
                child.signal(signal.SIGKILL)
                end=time.monotonic()+5
                while child.poll() is None:
                    check(time.monotonic()<end,'control retirement deadline');time.sleep(.01)
            child.close()
        for role in ('client1','build'):check(counters(role+'/cgroup.events')['populated']==0,'control descendants remain')
        fs.close()
    print(json.dumps({'verdict':'PASS','controls':result},sort_keys=True))


if __name__=='__main__':main(sys.argv[1])
