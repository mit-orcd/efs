#!/usr/bin/env python3
"""K171: the stepped cases of tests/test_k171_progress.py against the progress.c
of before its second review (28e1153b9).

usage: progress_before.py <empty work directory>   (from the source root)

The old code has no watches: a stub header makes them do nothing, as nothing
woke a waiter then. Each case runs alone under a 10 s limit.
"""
import ast
import subprocess
import sys
from pathlib import Path

OLD = '28e1153b9'
CASES = '''step_extends step_ended_silently step_once step_nested step_inner_longer
answer_after_end overlapping_jobs chain chain_holder_first chain_waiter_first
chain_woken chain_merged close_wakes own_wakes watch_wakes slot_wakes missed_wake
merge cancel cancel_before_sleep cancel_sleeping'''.split()
STUBS = '''struct efs_watch { int unused; };
static inline void efs_watch_set(struct efs_watch *w, struct efs_progress *r, struct efs_cv *c) { (void)w; (void)r; (void)c; }
static inline void efs_watch_drop(struct efs_watch *w) { (void)w; }
static inline void efs_cv_broadcast(struct efs_cv *c) { pthread_cond_broadcast(&c->cv); }
#endif
'''

root, work = Path.cwd(), Path(sys.argv[1])
work.mkdir(parents=True, exist_ok=True)
for name in ('progress.c', 'progress.h'):
    (work / name).write_bytes(subprocess.run(
        ['git', 'show', f'{OLD}:src/client/{name}'], check=True, capture_output=True).stdout)
header = (work / 'progress.h').read_text()
(work / 'progress.h').write_text(header[:header.rindex('#endif')] + STUBS)
harness = {}
for node in ast.parse((root / 'tests/test_k171_progress.py').read_text()).body:
    if isinstance(node, ast.Assign) and node.targets[0].id in ('COMMON', 'STEPPED'):
        exec(compile(ast.Module([node], []), 'harness', 'exec'), harness)
# The old record has no list of watches to look at.
(work / 'stepped.c').write_text(harness['STEPPED'].replace('!C.scope.own.watches', '1'))
subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wno-deprecated-declarations',
                '-DEFS_WAIT_HOOKS', f'-I{root}/include', f'-I{work}', str(work / 'stepped.c'),
                str(work / 'progress.c'), '-o', str(work / 'old')], check=True)
for case in CASES:
    try:
        r = subprocess.run([str(work / 'old'), case], capture_output=True, text=True, timeout=10)
        why = [x for x in r.stderr.splitlines() if 'ssert' in x]
        print(f'{"FAIL" if r.returncode else "PASS"}  {case}  {why[-1] if why else ""}')
    except subprocess.TimeoutExpired:
        print(f'HANG  {case}')
