#!/usr/bin/env python3
"""K171: the cases of the third review's item B in tests/test_k171_progress.py
against the progress.c of before it (05e554726).

usage: progress_before.py <empty work directory>   (from the source root)

The new calls are shims over the old ones. The wrong uses of item A were
accepted then; the mutants that remove each abort show that the aborts matter.
Each case runs alone under a 10 s limit. The harness is the test as it was at
ee22de498: later cases use calls the old file does not have. The earlier
comparison with 28e1153b9 is this script as of 7da8e4416, run on that checkout.
"""
import ast
import re
import subprocess
import sys
from pathlib import Path

OLD, HARNESS = '05e554726', 'ee22de498'
CASES = '''refused_retries held_beside_a_refusal chain_close overlapping_jobs
step_inner_longer merge'''.split()
# Included by the harness only, after the old header.
SHIMS = '''#include <string.h>
static inline uint64_t efs_wait_look(struct efs_wait *w, const struct efs_progress *s) { return efs_wait_until(w, s); }
static inline void efs_progress_set(struct efs_progress *s, const struct efs_cv *c) { (void)c; memset(s, 0, sizeof(*s)); }
static inline void shim_merge(struct efs_progress *s, const struct efs_progress *f, const struct efs_cv *c) { (void)c; efs_progress_merge(s, f); }
static inline void efs_progress_hand_over(struct efs_progress *s, const struct efs_progress *f) { efs_progress_merge(s, f); }
#define efs_progress_merge(s, f, c) shim_merge(s, f, c)
'''

root, work = Path.cwd(), Path(sys.argv[1])
work.mkdir(parents=True, exist_ok=True)
for name in ('progress.c', 'progress.h'):
    (work / name).write_bytes(subprocess.run(
        ['git', 'show', f'{OLD}:src/client/{name}'], check=True, capture_output=True).stdout)
(work / 'shims.h').write_text(SHIMS)
harness = {}
test = subprocess.run(['git', 'show', f'{HARNESS}:tests/test_k171_progress.py'],
                      check=True, capture_output=True, text=True).stdout
for node in ast.parse(test).body:
    if isinstance(node, ast.Assign) and node.targets[0].id in ('COMMON', 'STEPPED'):
        exec(compile(ast.Module([node], []), 'harness', 'exec'), harness)
code = harness['STEPPED']
assert code.count('#include "progress.h"\n') == 1
code = code.replace('#include "progress.h"\n', '#include "progress.h"\n#include "shims.h"\n')
# Fields the old record does not have, read only by cases not run here.
for new in ('closed_seq', 'step_since'):
    code = code.replace(f'->{new}', '->event_ms').replace(f'.{new}', '.event_ms')
# The pool line is newer than both: its cases are cut out.
code, cut = re.subn(r'/\* A bounded pool:.*?(?=static void case_free_lock)', '', code, flags=re.S)
code, names = re.subn(r'K\(line_\w+\),\s*', '', code)
assert cut == 1 and names == 4
(work / 'stepped.c').write_text(code)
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
