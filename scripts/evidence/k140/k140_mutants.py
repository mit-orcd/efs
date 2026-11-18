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
 ('startup sweep ignores a damaged session certificate', 'if(storage_fence_read(path,uuid,&floor)==EFS_OK)removed|=', 'storage_fence_read(path,uuid,&floor);removed|='),
 ('startup sweep removes nothing', 'removed|=stream_sweep_entry(dir,e->d_name,floor);\n        pthread_mutex_unlock', 'pthread_mutex_unlock'),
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
sys.exit(1 if bad else 0)
