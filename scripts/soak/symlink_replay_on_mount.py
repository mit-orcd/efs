#!/usr/bin/env python3
"""Leased, bounded committed CREATE reply-loss probe; compact evidence only."""
import errno
import json
import os
from pathlib import Path
import re
import signal
import time


def replay_proof(text):
    rows=re.findall(r'test-create-retry: stage=(\d+) seq=(\d+) ino=(\d+) identical=1',text)
    assert len(rows)==3 and [int(r[0]) for r in rows]==[0,1,2], 'missing or duplicate reply fault stages'
    assert len({(r[1],r[2]) for r in rows})==1, 'identity or inode changed'
    assert int(rows[0][1])>0 and int(rows[0][2])>0
    return dict(stages=[0,1,2],same_sequence=True,same_inode=True,full_request_asserted=True)


def run(root):
    root=Path(root);a=root/'mount-a';b=root/'mount-b'
    name='w58-live-retry';alias='soak-symlink-replay-alias'
    receipt=dict(purpose='atomic symlink committed reply loss and BUSY replay',verdict='NOTRUN')
    def admitted():
        lease=json.loads((root/'lease.json').read_text())
        if not lease['allow_write'] or lease['valid_until']<=time.time():
            raise RuntimeError('safety lease denied/expired')
    def deadline(*args):raise TimeoutError('probe120s')
    signal.signal(signal.SIGALRM,deadline);signal.alarm(120)
    try:
        admitted();(root/'symlink-replay.refuse').touch()
        target='../replayed-target'
        os.symlink(target,a/name)
        assert os.readlink(b/name)==target
        row=os.lstat(b/name)
        assert row.st_size==len(target)
        # Logs are bounded by service.py; inspect only their final64KiB.
        log_deadline=time.monotonic()+2
        while True:
            try:
                with (root/'client-a.log').open('rb') as f:
                    f.seek(0,2);f.seek(max(0,f.tell()-65536));tail=f.read().decode(errors='replace')
                receipt['replay']=replay_proof(tail)
                break
            except (FileNotFoundError,AssertionError):
                if time.monotonic()>=log_deadline:raise
                time.sleep(0.05)
        admitted()
        try:os.symlink(target,a/name)
        except FileExistsError:receipt['fresh_identity_errno']=errno.EEXIST
        else:raise AssertionError('fresh create did not report EEXIST')
        assert os.lstat(b/name).st_ino==row.st_ino and os.readlink(b/name)==target
        admitted();os.link(a/name,a/alias,follow_symlinks=False)
        (a/name).unlink()
        assert os.readlink(b/alias)==target
        (a/alias).unlink()
        receipt.update(verdict='PASS',peer_target_verified=True,hardlink_survived_unlink=True)
    except Exception as e:
        receipt.update(verdict='PROBE_ERROR',error=type(e).__name__,detail=(('errno='+str(e.errno)) if isinstance(e,OSError) else str(e)[:300]))
    finally:
        signal.alarm(0)
        for n in (name,alias):
            try:(a/n).unlink(missing_ok=True)
            except OSError as e:receipt['cleanup_errno']=e.errno
        (root/'symlink-replay.refuse').unlink(missing_ok=True)
        if 'cleanup_errno' in receipt:receipt['verdict']='PROBE_ERROR'
        tmp=root/'coverage.tmp';tmp.write_text(json.dumps(receipt));os.replace(tmp,root/'coverage.json')
    return receipt


if __name__=='__main__':
    result=run(Path(__file__).resolve().parent)
    raise SystemExit(0 if result['verdict']=='PASS' else 1)
