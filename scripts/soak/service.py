#!/usr/bin/env python3
"""Owned process group, two 1MiB logs, unchanged 2GiB emergency disk floor.
Usage: service.py ROOT NAME [--continuous] COMMAND [ARGS...]
Finite default lifetime is90000s. Continuous mode removes only that lifetime;
systemd memory bounds, disk checks and explicit owned termination still apply.
"""
import os,signal,subprocess,sys,threading,time,shutil
from pathlib import Path
LOG_BYTES=1048576
DISK_FLOOR=2*1024**3

def run(root,name,cmd,continuous=False):
    root=Path(root)
    if not name or Path(name).name!=name:raise ValueError('invalid owned log name')
    p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
    stopping=threading.Event()
    def stop(*args):
        stopping.set()
        if p.poll() is None:
            try:os.killpg(p.pid,signal.SIGTERM)
            except ProcessLookupError:pass
    old=signal.signal(signal.SIGTERM,stop)
    def log():
        path=root/(name+'.log');f=open(path,'ab');size=path.stat().st_size
        try:
            while True:
                b=p.stdout.read1(4096)
                if not b:break
                if size+len(b)>LOG_BYTES:
                    f.close();os.replace(path,root/(name+'.previous.log'));f=open(path,'wb');size=0
                f.write(b);f.flush();size+=len(b)
        finally:
            f.close();p.stdout.close()
    t=threading.Thread(target=log,daemon=True);t.start()
    end=None if continuous else time.monotonic()+90000
    try:
        while p.poll() is None:
            if stopping.is_set() or (end is not None and time.monotonic()>end) or shutil.disk_usage(root).free<DISK_FLOOR:
                stop()
                try:p.wait(timeout=20)
                except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL)
                break
            time.sleep(2)
        p.wait();t.join(timeout=3)
        (root/(name+'.exit')).write_text(str(p.returncode)+'\n')
        return p.returncode
    finally:
        signal.signal(signal.SIGTERM,old)
        if p.poll() is None:
            stop()
            try:p.wait(timeout=20)
            except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()

if __name__=='__main__':
    root,name,*cmd=sys.argv[1:]
    continuous=bool(cmd and cmd[0]=='--continuous')
    if continuous:cmd=cmd[1:]
    raise SystemExit(run(root,name,cmd,continuous))
