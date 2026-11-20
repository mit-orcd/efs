#!/usr/bin/env python3
"""Force an empty owned directory HASHED and test first/established remote lanes."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time


def lane(name):
    h=2166136261
    for b in name.encode():h=((h^b)*16777619)&0xffffffff
    return h%64


def names():
    selected=[];wanted=None
    for i in range(10000):
        name='cross-link-'+str(i);value=lane(name)
        if value%2 and (wanted is None or value==wanted):
            wanted=value;selected.append(name)
            if len(selected)==2:return selected
    raise AssertionError('no opposite-group lane witnesses')


def run(root):
    root=Path(root);a=root/'mount-a'/'soak-symlink-crossgroup';b=root/'mount-b'/a.name
    chosen=names();receipt=dict(purpose='first-use and established cross-group symlink creation',verdict='NOTRUN',targets_attempted=0,targets_passed=0)
    def admitted():
        lease=json.loads((root/'lease.json').read_text())
        if not lease['allow_write'] or lease['valid_until']<=time.time():
            raise RuntimeError('safety lease denied/expired')
    def deadline(*args):raise TimeoutError('probe120s')
    signal.signal(signal.SIGALRM,deadline);signal.alarm(120)
    try:
        admitted();a.mkdir();parent=a.stat().st_ino
        for operation in ('begin','finish'):
            for host in ('192.168.2.11','192.168.2.12','192.168.2.13'):
                admitted()
                r=subprocess.run([str(root/'bin/efs-mgmt'),'raft-dir',host+':19433',str(parent),operation],capture_output=True,text=True,timeout=35)
                match=re.search(r'raft-dir status=(\d+) rc=(-?\d+)',r.stdout)
                if not match:raise RuntimeError('ambiguous layout command; not retried')
                if r.returncode==0 and match.groups()==('0','0'):break
                if match.group(1)!='7':raise RuntimeError('layout command refused rc='+match.group(2))
            else:raise RuntimeError('no layout leader')
        receipt.update(layout_transition='begin/finish OK',parent_group=0 if parent&1 else 2,lane=lane(chosen[0]))
        for index,(name,target) in enumerate(zip(chosen,('x'*4095,'../second-target'))):
            admitted();receipt['targets_attempted']+=1
            os.symlink(target,a/name);row=os.lstat(b/name)
            assert (row.st_ino&1)!=(parent&1),'child did not land in opposite group'
            assert os.readlink(b/name)==target and row.st_size==len(target)
            receipt['targets_passed']+=1
        receipt.update(verdict='PASS',first_use_remote_lane=True,established_remote_lane=True)
    except Exception as e:
        receipt.update(verdict='PROBE_ERROR',error=type(e).__name__,detail=(('errno='+str(e.errno)) if isinstance(e,OSError) else str(e)[:300]))
    finally:
        signal.alarm(0)
        for name in chosen:
            try:(a/name).unlink(missing_ok=True)
            except OSError as e:receipt['cleanup_errno']=e.errno
        try:a.rmdir()
        except FileNotFoundError:pass
        except OSError as e:receipt['cleanup_errno']=e.errno
        if 'cleanup_errno' in receipt:receipt['verdict']='PROBE_ERROR'
        tmp=root/'coverage.tmp';tmp.write_text(json.dumps(receipt));os.replace(tmp,root/'coverage.json')
    return receipt


if __name__=='__main__':
    result=run(Path(__file__).resolve().parent)
    raise SystemExit(0 if result['verdict']=='PASS' else 1)
