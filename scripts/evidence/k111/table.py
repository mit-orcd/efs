#!/usr/bin/env python3
"""Markdown per-round table from one or more second_kill.py report.jsonl files."""
import json, sys
print('| Run | Rd | Mode | M | A | delay ms | kill after PUT ms | stripes logged need 2 | lost frags | first fsync | attempts (EIO) | fsync total s | later fsync | peer read |')
print('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
for path in sys.argv[1:]:
    tag = path.split('/')[-1].split('.')[0]
    for ln in open(path):
        r = json.loads(ln)
        if 'round' not in r:
            continue
        lm = [s for s in r.get('frag_states', []) if 'L' in s and 'M' in s]
        print(f"| {tag} | {r['round']} | {r['mode']} | {r['M']} | {r['A']} | {r['delay_ms']} | {r.get('kill_after_put_ms')} | "
              f"{r.get('stripe_need2')} | {r.get('lost_frags')} | {'EIO' if r.get('first_fsync_eio') else '0'} | "
              f"{r.get('fsync_attempts')} ({r.get('fsync_eio')}) | {r.get('fsync_total_s')} | "
              f"{'0' if r.get('fsync_ok') else 'EIO'} | {r.get('peer_read')} |")
