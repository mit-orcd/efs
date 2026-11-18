#!/usr/bin/env python3
"""Retain baseline, candidate and semantic mutants outside Git; no live gates.
Usage: python3 scripts/evidence/u2/run_guards.py /absolute/external/evidence-dir
Refuses existing output; compiler failures (unit rc=2) never count as kills.
"""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
root = Path(__file__).resolve().parents[3]
out = Path(sys.argv[1]).resolve()
if out.is_relative_to(root):
    raise SystemExit('evidence must be outside this Git worktree')
out.mkdir(parents=True, exist_ok=False)
base = '00d306feaf35400913ce9c24749470b11b858164'
lookup = Path('src/meta/meta_apply/lookup.c')
rmdir = Path('src/meta/meta_apply/readdir.c')
test = root / 'tests/test_k136_own_group.py'
def run(label, command, env=None):
    p = subprocess.run(command, cwd=root, text=True, capture_output=True, env=env)
    (out / (label + '.json')).write_text(json.dumps({
        'command': command, 'exit': p.returncode, 'stdout': p.stdout,
        'stderr': p.stderr, 'source_overrides': {k:v for k,v in (env or {}).items() if k in ('EFS_META_SOURCE','EFS_K136_ARTIFACT_DIR')}}, indent=2))
    print(label, 'exit', p.returncode)
    return p

def tree(name, old=False):
    dest = out / name
    for path in (lookup, rmdir, Path('src/server/raft_host.c'), Path('src/meta/meta_apply/namespace.c')):
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        text = subprocess.check_output(['git', 'show', f'{base}:{path}'], cwd=root, text=True) if old else (root/path).read_text()
        (dest/path).write_text(text)
    return dest

baseline = tree('baseline-source', old=True)
p = run('baseline', [sys.executable, str(test), '--source-root', str(baseline),
    '--case', 'lookup', '--artifacts-dir', str(out/'baseline-build')])
if p.returncode != 1 or 'absent parent is not hashed placement' not in p.stderr:
    raise SystemExit('baseline not a semantic regression failure')
p = run('rmdir-host-baseline', [sys.executable,str(test),'--source-root',str(baseline),
    '--case','host','--artifacts-dir',str(out/'rmdir-host-baseline-build')])
if p.returncode != 1 or 'foreign victim read' not in p.stderr:
    raise SystemExit('rmdir host baseline not a semantic regression failure')
p = run('rmdir-host-candidate', [sys.executable,str(test),'--case','host',
    '--artifacts-dir',str(out/'rmdir-host-candidate-build')])
if p.returncode:raise SystemExit('rmdir host candidate failed')
p = run('candidate', [sys.executable, str(test), '--artifacts-dir', str(out/'candidate-build')])
if p.returncode:
    raise SystemExit('candidate failed')

mutations = [
    ('old-lookup', lookup, None, None, 'lookup', 'absent parent is not hashed placement'),
    ('victim-read-first', rmdir,
     '    if (efs_raft_shard_group(efs_kv_inode_shard(dent.ino)) != group)',
     '    rc = efs_meta_apply_get_inode(kv, dent.ino, &row);\n    if (rc != EFS_OK) return rc;\n    if (efs_raft_shard_group(efs_kv_inode_shard(dent.ino)) != group)',
     'rmdir', 'foreign victim read'),
    ('foreign-lanes', rmdir, '    if (row.layout == EFS_META_LAYOUT_HASHED)\n        for',
     '    if (0 && row.layout == EFS_META_LAYOUT_HASHED)\n        for',
     'rmdir', 'foreign victim lane read'),
]
for name, path, before, after, case, assertion in mutations:
    dest = tree(name+'-source')
    text = (dest/path).read_text()
    if before is None:
        text = (baseline/path).read_text()
    else:
        if text.count(before) != 1:
            raise SystemExit('mutation anchor is not unique: '+name)
        text = text.replace(before, after)
    (dest/path).write_text(text)
    p = run(name, [sys.executable, str(test), '--source-root', str(dest),
        '--case', case, '--artifacts-dir', str(out/(name+'-build'))])
    if p.returncode != 1 or assertion not in p.stderr:
        raise SystemExit('mutant survived or setup failed: '+name)
    print(name, 'KILLED by', assertion)

# Also preserve absent-parent CREATE/MKDIR controls while retaining the
# already-merged captured-parent path as a positive control.
sys.path.insert(0, str(root/'tests'))
import csrc
module = csrc.module('meta_apply')
create_path = root/'src/meta/meta_apply/create.c'
current_create = create_path.read_text()
old_create = subprocess.check_output(['git','show',base+':src/meta/meta_apply/create.c'],cwd=root,text=True)
def body(text, head):
    start=text.index(head);return text[start:text.index('\n}',start)+2]
for label, restored in [('create-candidate', None), ('create-baseline', 'both'),
                        ('create-old-missing-parent', 'static int create_file_batch('),
                        ('mkdir-old-missing-parent', 'static int mkdir_batch(')]:
    changed=current_create
    if restored == 'both':
        changed=old_create
    elif restored:
        changed=changed.replace(body(changed,restored),body(old_create,restored))
    target=out/(label+'.c')
    target.write_text(module.replace(current_create,changed))
    env=dict(os.environ,EFS_META_SOURCE=str(target),EFS_K136_ARTIFACT_DIR=str(out/(label+'-build')))
    p=run(label,[sys.executable,str(root/'tests/test_k136_create_capture.py')],env=env)
    if restored is None:
        if p.returncode:raise SystemExit('CREATE candidate failed')
    elif p.returncode != 1 or 'foreign lookup' not in p.stderr:
        raise SystemExit('CREATE baseline/mutant survived or setup failed: '+label)
    else:print(label,'semantic absence control KILLED')

run('source-id', ['git','rev-parse','HEAD'])
run('source-diff', ['git','diff','--','src','include','tests','Makefile'])
(out/'source-hashes.json').write_text(json.dumps({str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
    for p in [root/lookup,root/rmdir,root/'src/server/raft_host.c',root/'include/efs/meta_apply.h',test,
              root/'tests/test_meta_apply.c',create_path,root/'tests/test_k136_create_capture.py',root/'Makefile',root/'tests/budgets.tsv']},indent=2))
files=sorted(p for p in out.rglob('*') if p.is_file())
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out))+'\n' for p in files))
print('baseline FAIL, candidate PASS, five semantic mutants KILLED; live qualification NOTRUN')
