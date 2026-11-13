#!/usr/bin/env python3
"""Task GH: one table row per run directory written by gh_runs.sh (or a batch R .log + .tmplogs pair).

usage: summarize.py DIR...      DIR = <artifacts>/NAME with stdout.log and run/ ; prints TSV
columns: run, longest writer's write seconds, verdict, final fsync errnos, fsync landing (fsync_vs_outage.py), first EIO fragments= field,
post-recovery fsync (--post-fsync only), REPORT recv retries that count (bound, deadline or no cut field), then conn-cuts in brackets (older reports: all retries, then conn-cuts), max REPORT ms.
"""
import json, re, subprocess, sys
from pathlib import Path

here = Path(__file__).resolve().parent
print('run\twrite_s\tverdict\tfinal_fsync_errno\tlanding\tfirst_EIO_fragments\tpost_recovery_fsync\treport_recv_retries(conn-cut)\treport_max_ms')
for d in map(Path, sys.argv[1:]):
    run = d / 'run'
    rep = json.load(open(run / 'report.json'))
    ck = rep['checks']
    land = subprocess.run([sys.executable, str(here / 'fsync_vs_outage.py'), str(d / 'stdout.log'), str(run)],
                          capture_output=True, text=True).stdout.strip()
    landing = re.search(r'\b(BEFORE-LAST-KILL|OUTAGE|RECOVERY-FENCE|AFTER)\b.*', land)
    frag = ''
    for l in open(run / 'logs' / 'fuse-mnt.log', errors='replace'):
        m = re.search(r'fsync ino=\d+ chunk=\d+ .*fragments=(\w+): (\d) of 3 durable; need 2', l)
        if m:
            frag = m.group(1)
            break
    cut = sum(1 for l in open(run / 'logs' / 'fuse-mnt.log', errors='replace')
              if re.search(r'inode-rpc: retry type=67 .*why=recv', l) and 'cut=conn' in l)
    post = ck.get('post_recovery_fsync') or rep.get('post_recovery_fsync')
    post = ' '.join(f"{p['label']}:rc={p.get('errno', p.get('rc'))}" for p in post) if post else ''
    print('\t'.join([d.name, f"{max(w['write_seconds'] for w in rep['writers']):.1f}", rep['verdict'], ','.join(map(str, sorted({w['final_fsync_errno'] for w in rep['writers']}))),
                     landing.group(0) if landing else land, frag or '-', post or '-',
                     f"{ck['report_recv_timeouts']}({ck.get('report_recv_conn_cuts', cut)})", str(ck['report_max_ms'])]))
