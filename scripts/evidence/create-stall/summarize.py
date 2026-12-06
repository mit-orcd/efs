#!/usr/bin/env python3
"""One line per shape from create_saturation.py output: summarize.py FILE.jsonl..."""
import json, sys
for f in sys.argv[1:]:
    print(f.rsplit('/', 1)[-1])
    for line in open(f):
        d = json.loads(line)
        if 'shape' not in d:
            continue
        L = d['latency']
        c = lambda n: '/'.join(str(L.get(n, {}).get(k)) for k in ('p50_ms', 'p99_ms', 'max_ms')) if n in L else '-'
        print(f"{d['shape']:7} {d['files_per_s']:6}/s mounts={d['per_mount_per_s']} thr={d['per_thread_files_min_max']} "
              f"commits/s={d['commits_per_s']} c/file={d['commits_per_file']} sec={d['per_second']} "
              f"open={c('open')} pw={c('pwrite')} fsync={c('fsync')} close={c('close')} err={d['errors']} stuck={d['stuck']}")
