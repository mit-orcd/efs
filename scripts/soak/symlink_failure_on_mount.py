#!/usr/bin/env python3
"""Bounded probe on controller-owned mounts; requires a current safety lease."""
import errno
import json
import os
from pathlib import Path
import signal
import stat
import time


def run(root):
    root=Path(root);a=root/'mount-a';b=root/'mount-b'
    receipt=dict(purpose='post-CREATE symlink refusal diagnostic',verdict='NOTRUN')
    def admitted():
        lease=json.loads((root/'lease.json').read_text())
        if not lease['allow_write'] or lease['valid_until']<=time.time():
            raise RuntimeError('safety lease denied/expired')
    def deadline(*args):raise TimeoutError('probe120s')
    signal.signal(signal.SIGALRM,deadline);signal.alarm(120)
    try:
        admitted();(root/'symlink-target.refuse').touch()
        try:os.symlink('target',a/'soak-symlink-fault')
        except OSError as e:receipt['errno']=e.errno
        else:raise AssertionError('injected refusal did not reach caller')
        assert receipt['errno']==errno.EBUSY,receipt
        assert not (root/'symlink-target.refuse').exists(),'hook not reached'
        row=os.lstat(b/'soak-symlink-fault')
        receipt.update(peer_entry_exists=True,peer_size=row.st_size,peer_is_symlink=stat.S_ISLNK(row.st_mode))
        assert receipt['peer_is_symlink'] and row.st_size==0,receipt
        admitted();(a/'soak-symlink-fault').unlink()
        admitted();os.symlink('target',a/'soak-symlink-fault')
        assert os.readlink(b/'soak-symlink-fault')=='target'
        (a/'soak-symlink-fault').unlink()
        receipt.update(verdict='KNOWN_PARTIAL_CREATE_REPRODUCED',fresh_create_after_cleanup_verified=True)
    except Exception as e:
        receipt.update(verdict='PROBE_ERROR',error=type(e).__name__,detail=str(e)[:300])
    finally:
        signal.alarm(0)
        # Deletion is allowed during a drain; only the private probe name.
        try:(a/'soak-symlink-fault').unlink(missing_ok=True)
        except OSError as e:receipt['cleanup_error']=str(e)[:200]
        tmp=root/'coverage.tmp';tmp.write_text(json.dumps(receipt));os.replace(tmp,root/'coverage.json')
    return receipt


if __name__=='__main__':
    result=run(Path(__file__).resolve().parent)
    raise SystemExit(0 if result['verdict']=='KNOWN_PARTIAL_CREATE_REPRODUCED' else 1)
