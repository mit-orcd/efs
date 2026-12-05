#!/usr/bin/env python3
"""K236 review condition D1: each wired mode of tests/test_k236_cross_mount.py is shown red once against a mutant
of the behaviour it guards.

Run from the repository root of a built tree on a Linux gate host (FUSE, libfuse 3.17.4 or newer), TMPDIR private.
Each mutant is written into the source, the daemons and clients are rebuilt, the mode is run (it must fail), and
the file is restored; the last step rebuilds the unchanged tree. Prints KILLED or SURVIVED per mutant; exit status 1
if one survives or does not apply. Takes about 15 minutes."""
import pathlib, subprocess, sys

root = pathlib.Path(__file__).resolve().parents[3]
D = 'src/client/efs_fuse/delegation.c'
BUILD = ['make', '-j16', 'efsd', 'efs-fuse', 'efs-mgmt', 'tests/faults/efsd', 'tests/faults/fullwait-client']
# (mode, what the mutant takes away, file, old, new, occurrences)
MUTANTS = [
    ('', 'a write without cache rights is not committed inside the call', D,
     '        use->shared = !f->exclusive;', '        use->shared = 0;', 1),
    ('--recovery', 'a fenced session counts as terminated without the attestation', 'src/meta/session.c',
     '    if (!attest)\n        return EFS_ERR_BUSY;', '    if (!attest)\n        return EFS_OK;', 1),
    ('--cancel-stat', 'a killed stat() is not noticed while parked', D,
     'int interrupted = !stop && fuse_req_interrupted(p->req);', 'int interrupted = 0;', 2),
    ('--worker-pressure', 'a waiting stat() keeps its FUSE worker', D,
     '            rc = park_attr(b, &seen, &w, last);\n            break;', '            (void)park_attr;', 1),
    ('--open-pressure', 'a waiting open() keeps its FUSE worker', D,
     'rc = opening_call ? try_open_attach(f) : reconcile(f, 1, 0);', 'rc = reconcile(f, 1, 0);', 1),
    ('--independent-recall', 'one recall worker for all files', D,
     '#define RECALL_WORKERS 4', '#define RECALL_WORKERS 1', 1),
    ('--lost-owner-replies', 'a lost grant or surrender reply is final', D,
     '    *waiting = rc == EFS_OK ? 2 : 1;\n    return rc;', '    *waiting = rc == EFS_OK ? 2 : 0;\n    return rc;', 1),
    ('--lost-access-reply', 'no second look after a lost reply or an election', D,
     'if (rc != EFS_OK && !(waiting && (rc == EFS_ERR_STALE || election_in_progress(rc)))) {', 'if (rc != EFS_OK) {', 1),
    ('--contended-recall', 'a lookup passes a recall the holder has not answered', D,
     '    if (v.barrier && v.phase == EFS_DELEG_PAUSED)\n        return rc;', '    if (v.barrier)\n        return rc;', 1),
]
only = sys.argv[1:]
bad = 0
touched = {}
try:
    for mode, what, name, old, new, count in MUTANTS:
        if only and (mode or 'default') not in only:
            continue
        path = root / name
        orig = touched.setdefault(path, path.read_text())
        label = f'{mode or "default"}: {what}'
        if orig.count(old) != count:
            print(label, 'DID NOT APPLY', flush=True)
            bad += 1
            continue
        path.write_text(orig.replace(old, new))
        try:
            if subprocess.run(BUILD, cwd=root, capture_output=True).returncode:
                print(label, 'DID NOT BUILD', flush=True)
                bad += 1
                continue
            try:
                rc = subprocess.run([sys.executable, 'tests/test_k236_cross_mount.py'] + ([mode] if mode else []),
                                    cwd=root, capture_output=True, timeout=600).returncode
            except subprocess.TimeoutExpired:
                rc = 'timeout'
            print(label, f'KILLED (rc={rc})' if rc else 'SURVIVED', flush=True)
            bad += not rc
        finally:
            path.write_text(orig)
finally:
    for path, orig in touched.items():
        path.write_text(orig)
    subprocess.run(BUILD, cwd=root, capture_output=True)
sys.exit(1 if bad else 0)
