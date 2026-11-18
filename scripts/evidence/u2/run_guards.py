#!/usr/bin/env python3
"""Retain baseline, candidate and semantic mutants outside Git; no live gates.
Usage: python3 scripts/evidence/u2/run_guards.py /absolute/external/evidence-dir
Refuses existing output; compiler failures (unit rc=2) never count as kills.
"""
from pathlib import Path
import hashlib
import json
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
def run(label, command):
    p = subprocess.run(command, cwd=root, text=True, capture_output=True)
    (out / (label + '.json')).write_text(json.dumps({
        'command': command, 'exit': p.returncode, 'stdout': p.stdout,
        'stderr': p.stderr}, indent=2))
    print(label, 'exit', p.returncode)
    return p

def tree(name, old=False):
    dest = out / name
    for path in (lookup, rmdir):
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        text = subprocess.check_output(['git', 'show', f'{base}:{path}'], cwd=root, text=True) if old else (root/path).read_text()
        (dest/path).write_text(text)
    return dest

baseline = tree('baseline-source', old=True)
p = run('baseline', [sys.executable, str(test), '--source-root', str(baseline),
    '--case', 'lookup', '--artifacts-dir', str(out/'baseline-build')])
if p.returncode != 1 or 'absent parent is not hashed placement' not in p.stderr:
    raise SystemExit('baseline not a semantic regression failure')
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

run('source-id', ['git','rev-parse','HEAD'])
run('source-diff', ['git','diff','--','src','include','tests','Makefile'])
(out/'source-hashes.json').write_text(json.dumps({str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
    for p in [root/lookup,root/rmdir,root/'src/server/raft_host.c',root/'include/efs/meta_apply.h',test,
              root/'tests/test_meta_apply.c',root/'Makefile',root/'tests/budgets.tsv']},indent=2))
files=sorted(p for p in out.rglob('*') if p.is_file())
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out))+'\n' for p in files))
print('baseline FAIL, candidate PASS, three semantic mutants KILLED; live qualification NOTRUN')
