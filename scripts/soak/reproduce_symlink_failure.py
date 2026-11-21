#!/usr/bin/env python3
"""Manual Linux FUSE probe; a known partial-create result is NOT a fixed verdict.
Build normal all + tests/faults/symlink-client. Uses three private 1G members,
two mounts and a one-shot target-write refusal. Keeps only a compact receipt.
"""
import errno
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tests'))
import k33_daemons as k


def main():
    if not k.fuse_ok():raise SystemExit('NOTRUN: Linux FUSE required')
    k.EFSD=k.root/'efsd';k.FUSE=k.root/'tests/faults/symlink-client'
    if shutil.disk_usage('/data1/efs').free <= 5*1024**3:
        raise SystemExit('NOTRUN: data disk guard')
    mem=int(next(x.split()[1] for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))
    if mem<=200*1024 or shutil.disk_usage('/').free<=1024**3:
        raise SystemExit('NOTRUN: memory/OS disk guard')
    work=Path(tempfile.mkdtemp(prefix='efs-symlink-refusal-',dir=os.environ.get('TMPDIR')))
    env={n:v for n,v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT']='tcp';marker=work/'refuse-target'
    env['EFS_FAULT_SYMLINK_TARGET_FILE']=str(marker)
    c=k.Cluster(work,'c',(1,2,3),env);mounts=[]
    receipt=dict(test='symlink-post-create-refusal',verdict='NOTRUN',closed=False)
    try:
        for i in (1,2,3):c.start(i,join=None if i==1 else 1,quota='1G')
        c.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
        mounts.append(k.Mount(c,1,'a'));mounts.append(k.Mount(c,2,'b'))
        a,b=(m.path for m in mounts)
        marker.touch()
        try:os.symlink('target',a/'soak-symlink-fault')
        except OSError as e:receipt['errno']=e.errno
        else:raise AssertionError('injected refusal did not reach caller')
        assert receipt['errno']==errno.EBUSY and not marker.exists(),receipt
        assert mounts[0].text().count('test-symlink-target-refused ino=')==1
        row=os.lstat(b/'soak-symlink-fault')
        receipt.update(peer_entry_exists=True,peer_size=row.st_size,peer_is_symlink=stat.S_ISLNK(row.st_mode))
        assert receipt['peer_is_symlink'] and row.st_size==0,receipt
        receipt['verdict']='KNOWN_PARTIAL_CREATE_REPRODUCED'
        # No other writer exists in this private fixture; delete only our name.
        (a/'soak-symlink-fault').unlink()
        os.symlink('target',a/'soak-symlink-fault')
        assert os.readlink(b/'soak-symlink-fault')=='target'
        (a/'soak-symlink-fault').unlink()
    finally:
        processes=list(c.procs.values())
        try:
            for m in reversed(mounts):
                m.closing=True
                subprocess.run(['fusermount3','-u',str(m.path)],check=True,timeout=15)
                m.p.wait(timeout=20)
                assert not m.mounted() and m.p.returncode==0
                c.mounts.remove(m);m.log.close()
            c.stop_all()
            receipt['closed']=all(p.poll() is not None for p in processes)
            assert receipt['closed'] and not c.notes,receipt
            shutil.rmtree(work)
            receipt['raw_pruned']=True
        except Exception as e:
            receipt.update(cleanup_error=str(e)[:300],retained_fixture=str(work))
            raise
        finally:
            print(json.dumps(receipt,sort_keys=True),flush=True)



if __name__=='__main__':main()
