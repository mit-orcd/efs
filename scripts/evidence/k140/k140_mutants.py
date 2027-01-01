#!/usr/bin/env python3
"""K140 mutants. Run from the root of a scratch COPY of the tree (it edits sources in place and restores them).
Each mutant breaks one part of the stream certificate sweep; tests/test_put_stream_sweep must fail.
  python3 scripts/evidence/k140/k140_mutants.py      exit 1 if any mutant survives or does not compile"""
import subprocess, sys
F = 'src/server/put_fence.c'
M = [
 ('sweeps one epoch too early (epoch == floor)', 'ep>=floor)return 0', 'ep>floor)return 0'),
 ('floor raise does not sweep', 'stream_sweep_uuid(s,uuid,floor>old?floor:old);}', '}'),
 ('temporaries are not swept', 'if(!strstr(epoch,".tmp.")){', 'if(1){'),
 ('replayed seal below the floor writes a certificate', 'if(rc==EFS_OK && epoch<sfloor){', 'if(0){'),
 ('startup sweep ignores a damaged session certificate', 'int rc=storage_fence_read(path,uuid,&floor);\n        if(rc==EFS_OK)rc=session_floor_durable', 'int rc=storage_fence_read(path,uuid,&floor);rc=EFS_OK;\n        if(rc==EFS_OK)rc=session_floor_durable'),
 ('seal at epoch == floor is skipped (epoch<=sfloor)', 'sfloor);\n    if(rc==EFS_OK && epoch<sfloor){', 'sfloor);\n    if(rc==EFS_OK && epoch<=sfloor){'),
 ('replayed seal acts on a floor whose directories are not synced', 'if(rc==EFS_OK && epoch<sfloor)rc=session_floor_durable', 'if(0)rc=session_floor_durable'),
 ('startup sweep acts on an unsynced floor', 'if(rc==EFS_OK)rc=session_floor_durable((unsigned)(mu-put_session_mu),path,uuid,floor);\n        if(rc==EFS_OK)removed', 'if(rc==EFS_OK)removed'),
 ('startup sweep removes nothing', 'removed|=stream_sweep_entry(dir,e->d_name,floor);\n        pthread_rwlock_unlock', 'pthread_rwlock_unlock'),
]
bad = 0
for name, old, new in M:
    src = open(F).read()
    if old not in src:
        print('NOMATCH', name); bad += 1; continue
    open(F, 'w').write(src.replace(old, new, 1))
    try:
        subprocess.run(['rm', '-f', 'tests/test_put_stream_sweep'])
        if subprocess.run(['make', 'tests/test_put_stream_sweep'], capture_output=True).returncode:
            print('BUILDFAIL', name, '(not a kill)'); bad += 1; continue
        r = subprocess.run(['./tests/test_put_stream_sweep'], capture_output=True)
        print('KILLED  ' if r.returncode else 'SURVIVED', name, flush=True)
        bad += r.returncode == 0
    finally:
        open(F, 'w').write(src)
        subprocess.run(['rm', '-f', 'tests/test_put_stream_sweep'])
# recovery.c mutants: the named test must fail
R = 'src/server/recovery.c'
for name, old, new in [
 ('recovery never sweeps after the session ledger', '    server_put_stream_sweep_all(rv.s);\n    efs_telemetry_log', '    efs_telemetry_log'),
 ('recovery never calls the stream sweep without a session directory', '            server_put_stream_sweep_all(rv.s);\n            return 0;', '            return 0;'),
]:
    src = open(R).read()
    if old not in src:
        print('NOMATCH', name); sys.exit(1)
    open(R, 'w').write(src.replace(old, new, 1))
    try:
        r = subprocess.run(['python3', 'tests/test_recovery_stream_sweep.py'], capture_output=True)
        print('KILLED  ' if r.returncode else 'SURVIVED', name, flush=True)
        bad += r.returncode == 0
    finally:
        open(R, 'w').write(src)
sys.exit(1 if bad else 0)
