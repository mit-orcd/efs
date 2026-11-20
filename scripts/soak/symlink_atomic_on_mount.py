#!/usr/bin/env python3
"""Bounded atomic symlink acceptance on owned mounts; no payload retention."""
import errno
import json
import os
from pathlib import Path
import signal
import stat
import time


def run(root):
    root=Path(root);a=root/'mount-a';b=root/'mount-b'
    name='soak-symlink-fault';alias='soak-symlink-alias'
    receipt=dict(purpose='atomic symlink pre-create refusal and peer target checks',verdict='NOTRUN',targets_passed=0,targets_attempted=0)
    def admitted():
        lease=json.loads((root/'lease.json').read_text())
        if not lease['allow_write'] or lease['valid_until']<=time.time():
            raise RuntimeError('safety lease denied/expired')
    def deadline(*args):raise TimeoutError('probe120s')
    signal.signal(signal.SIGALRM,deadline);signal.alarm(120)
    try:
        admitted();(root/'symlink-create.refuse').touch()
        try:os.symlink('target',a/name)
        except OSError as e:receipt['refusal_errno']=e.errno
        else:raise AssertionError('injected refusal did not reach caller')
        assert receipt['refusal_errno']==errno.EBUSY,receipt
        assert not (root/'symlink-create.refuse').exists(),'hook not reached'
        for mount in (a,b):
            try:os.lstat(mount/name)
            except FileNotFoundError:pass
            else:raise AssertionError('pre-create refusal left a visible entry')
        receipt['refusal_left_no_entry']=True
        for target in ('x','../relative/target','unicode-ñ','x'*4095):
            admitted();receipt['targets_attempted']+=1
            os.symlink(target,a/name)
            row=os.lstat(b/name)
            assert stat.S_ISLNK(row.st_mode) and row.st_size==len(os.fsencode(target))
            assert os.readlink(b/name)==target
            admitted();os.rename(a/name,a/alias)
            assert os.readlink(b/alias)==target
            (a/alias).unlink()
            receipt['targets_passed']+=1
        receipt.update(verdict='PASS',fresh_create_without_cleanup_verified=True)
    except Exception as e:
        receipt.update(verdict='PROBE_ERROR',error=type(e).__name__,detail=(('errno='+str(e.errno)) if isinstance(e,OSError) else str(e)[:300]))
    finally:
        signal.alarm(0)
        for n in (name,alias):
            try:(a/n).unlink(missing_ok=True)
            except OSError as e:receipt['cleanup_error']=str(e)[:200]
        (root/'symlink-create.refuse').unlink(missing_ok=True)
        if 'cleanup_error' in receipt:receipt['verdict']='PROBE_ERROR'
        tmp=root/'coverage.tmp';tmp.write_text(json.dumps(receipt));os.replace(tmp,root/'coverage.json')
    return receipt


if __name__=='__main__':
    result=run(Path(__file__).resolve().parent)
    raise SystemExit(0 if result['verdict']=='PASS' else 1)
