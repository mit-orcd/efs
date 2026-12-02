#!/usr/bin/env python3
"""K171 section 51: which functions a replay can reach, by name, in src/client at a revision.

reach.py <rev> [root ...]   (run in the repository). A function "calls" every defined function whose name appears in
its body, so a path may be false (a shared job pool) while "NOT REACHED" holds unless a call goes through a pointer
with another name. Reading aid, not proof.
"""
import re, subprocess, sys, glob
rev = sys.argv[1]
files = [f for f in subprocess.run(['git','ls-tree','-r','--name-only',rev,'src/client','include'],capture_output=True,text=True).stdout.split() if f.endswith(('.c','.h'))]
fn = {}
for f in files:
    src = subprocess.run(['git','show',f'{rev}:{f}'],capture_output=True,text=True,errors='replace').stdout
    src = re.sub(r'/\*.*?\*/', lambda m: '\n'*m.group(0).count('\n'), src, flags=re.S)
    src = re.sub(r'//[^\n]*', '', src)
    for m in re.finditer(r'^(?:[A-Za-z_][\w \t\*]*?[ \t\*\n])??([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:__attribute__\(\(.*?\)\)\s*)?\{', src, re.M):
        name = m.group(1)
        if name in ('if','for','while','switch'): continue
        i = m.end(); depth = 1
        while i < len(src) and depth:
            depth += {'{':1,'}':-1}.get(src[i],0); i += 1
        fn.setdefault(name, []).append((f, src[m.end():i]))
calls = {n: {w for _, b in v for w in re.findall(r'\b([A-Za-z_]\w*)\b', b) if w != n} for n, v in fn.items()}
def path(a, b):
    seen = {a: None}; q = [a]
    for x in q:
        for y in sorted(calls.get(x, ())):
            if y in fn and y not in seen:
                seen[y] = x; q.append(y)
    if b not in seen: return None
    p = [b]
    while seen[p[-1]]: p.append(seen[p[-1]])
    return p[::-1]
roots = sys.argv[2:] or ['stale_repull_replay','report_replay_snapshot','dcache_replay_stale_ex','replay_span_without_body','report_replay_stale']
sinks = ['dcache_take','dcache_body_to_rdcache','dcache_note_committed','dcache_drop_locked','efs_dcache_retire_clipped','efs_dcache_complete_publication','efs_dcache_consume_publication','dcache_flush_slot_inner_budgeted','efs_buf_pressure_renew','dcache_body_first_put']
for r in roots:
    for s in sinks:
        p = path(r, s)
        if p: print(f'{r} -> {s}: ' + ' > '.join(p))
        elif s == 'dcache_take': print(f'{r} -> dcache_take: NOT REACHED')
print('callers of dcache_take:', sorted(n for n in calls if 'dcache_take' in calls[n]))
print('writers of room_noted:', sorted(n for n,v in fn.items() if any(re.search(r'room_noted\s*=', b) for _,b in v)))
print('functions', len(fn))
for s in ['dcache_store_owned_locked','efs_client_append_stage_commit','dcache_take']:
    print(s, '<-', sorted(n for n in calls if s in calls[n]))
for s in ['dcache_merge_owned','efs_dcache_admit_lane_write_run','fuse_append_prepared']:
    print(s, '<-', sorted(n for n in calls if s in calls[n]))
print('--- callers, transitively, of dcache_take')
seen=['dcache_take']
for x in seen:
    up=sorted(n for n in calls if x in calls[n])
    print(f'  {x} <- {", ".join(up) or "(no caller in src/client)"}')
    seen += [u for u in up if u not in seen]
