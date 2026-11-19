#!/usr/bin/env python3
"""K142 mutants: each mutation of the ordered wait must be killed by the named test.

Run from the root of a tree where `make efs-fuse efsd tests/faults/efsd tests/test_append_queue` has run:
  python3 scripts/evidence/k142/mutants.py [name ...]
Each mutant is applied to a copy of the tree (cp -a into $TMPDIR), rebuilt, run against its test, and must
FAIL there (exit status nonzero). Prints KILLED / SURVIVED per mutant; exit status 1 if one survived.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

GATE = 'src/server/raft_host.c'
MUTANTS = [
    # name, file, old, new, test command
    ('new-writes-bypass', GATE, 'if(st!=EFS_AQ_HEAD && host_append_holds_open(h,ino,len,q))return EFS_OK;',
     'if(st==EFS_AQ_ABSENT || (st!=EFS_AQ_HEAD && host_append_holds_open(h,ino,len,q)))return EFS_OK;',
     ['python3', 'tests/test_k142_ordered_wait.py']),
    ('no-queue', GATE, '    if(st==EFS_AQ_NONE)return EFS_OK;\n    int rc=host_append_authority(h,hint);',
     '    return EFS_OK;\n    int rc=host_append_authority(h,hint);',
     ['python3', 'tests/test_k142_ordered_wait.py']),
    ('head-is-newest', 'src/server/append_queue.c', 'q->e[i].arrival < head->arrival', 'q->e[i].arrival > head->arrival',
     ['./tests/test_append_queue']),
    ('lease-never-expires', 'src/server/append_queue.c', 'now > e->last_ms + EFS_AQ_LEASE_MS', '0',
     ['./tests/test_append_queue']),
    ('join-moves-entry', 'src/server/append_queue.c', '    if (e)\n        e->last_ms = now;', '    if (e)\n        e->last_ms = now, e->arrival = q->next++;',
     ['./tests/test_append_queue']),
    ('wall-clock-underflow', 'src/server/append_queue.c', 'now > e->last_ms + EFS_AQ_LEASE_MS', 'now - e->last_ms > EFS_AQ_LEASE_MS',
     ['./tests/test_append_queue']),
    ('rev-no-leave', GATE, '        efs_aq_leave(&host_append_queue,ino,q->id.client_uuid);', '        (void)0;',
     ['python3', 'tests/test_append_reservation_reply.py']),
    ('rev-lease-100ms', 'src/server/append_queue.h', '#define EFS_AQ_LEASE_MS 1000u', '#define EFS_AQ_LEASE_MS 100u',
     ['./tests/test_append_queue']),
    ('full-table-refuses', GATE, 'if(efs_aq_join(&host_append_queue,ino,u)<0)return EFS_OK;', '(void)efs_aq_join(&host_append_queue,ino,u);',
     ['python3', 'tests/test_append_reservation_reply.py']),
    ('holder-refused', GATE, 'if(st!=EFS_AQ_HEAD && host_append_holds_open(h,ino,len,q))return EFS_OK;',
     'if(0 && host_append_holds_open(h,ino,len,q))return EFS_OK;',
     ['python3', 'tests/test_k137_shared_append.py']),
]


def main():
    root = Path.cwd()
    want = set(sys.argv[1:])
    bad = 0
    for name, f, old, new, cmd in MUTANTS:
        if want and name not in want: continue
        work = Path(tempfile.mkdtemp(prefix='efs-k142-mut-', dir=os.environ.get('TMPDIR')))
        tree = work / 't'
        shutil.copytree(root, tree, symlinks=True)
        p = tree / f
        s = p.read_text()
        assert old in s, f'{name}: pattern not found in {f}'
        p.write_text(s.replace(old, new, 1))
        b = subprocess.run(['make', '-j16', 'efs-fuse', 'efsd', 'tests/faults/efsd', 'tests/test_append_queue'], cwd=tree,
                           capture_output=True, text=True)
        if b.returncode:
            print(f'{name}: BUILD FAILED\n{b.stderr[-800:]}'); bad += 1
        else:
            r = subprocess.run(cmd, cwd=tree, capture_output=True, text=True)
            killed = r.returncode != 0
            why = next((l.strip() for l in (r.stderr + r.stdout).splitlines()[::-1]
                        if 'ssert' in l or 'Error' in l or 'FAIL' in l), '')[:200]
            print(f'{name}: {"KILLED" if killed else "SURVIVED"} by {" ".join(cmd)} (rc {r.returncode}) {why}', flush=True)
            bad += not killed
        shutil.rmtree(work, ignore_errors=True)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
