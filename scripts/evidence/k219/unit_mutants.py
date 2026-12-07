#!/usr/bin/env python3
"""K219 review follow-up: each source mutant must fail the unit harnesses named with it.

From the root of the tree: python3 scripts/evidence/k219/unit_mutants.py
Copies include/, src/ and tests/ to a temporary directory per mutant; needs a C compiler, builds nothing in the tree.
Exit 0 when every mutant fails every harness named.
"""
import shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path.cwd()
VERDICT = '*aborted = rc == EFS_ERR_STALE ? 2 : rc == EFS_OK && decision == EFS_TXN_ABORT;'
RETIRE = ('rc=efs_meta_retire_append_barriers(h->kv,ino,&q->id,&t,&host_retire_ops,&ctx);\n'
          '        if(rc!=EFS_OK)return ')
PRUNE = ('rc=host_propose_wait(h,efs_raft_shard_group(efs_kv_inode_shard(ino)),cmd,sizeof(cmd),hint);\n'
         '        if(rc!=EFS_OK)return ')
BUSY = 'rc==EFS_ERR_STALE?EFS_ERR_BUSY:rc;'
DECIDES = ['test_append_cohort', 'test_append_prepare_batch']
MUTANTS = {
    'reclaimed-stays-proto': (VERDICT, '*aborted = rc == EFS_OK && decision == EFS_TXN_ABORT;', DECIDES),
    'read-failure-ignored': ('    if(seen!=EFS_OK)return seen;\n    if(!aborted)return rc;',
                             '    (void)seen;\n    if(!aborted)return rc;', DECIDES),
    'execute-stale-raw': ('        if(rc==EFS_ERR_STALE)rc=EFS_ERR_BUSY;\n    }\n    free(plan);return rc;',
                          '    }\n    free(plan);return rc;', ['test_append_extent']),
    'retire-stale-raw': (RETIRE + BUSY, RETIRE + 'rc;', ['test_append_extent']),
    'prune-stale-raw': (PRUNE + BUSY, PRUNE + 'rc;', ['test_append_extent']),
}
bad = 0
for name, (old, new, tests) in MUTANTS.items():
    with tempfile.TemporaryDirectory(prefix='efs-k219-mut-') as td:
        tree = Path(td) / 't'
        for sub in ('include', 'src', 'tests'):
            shutil.copytree(ROOT / sub, tree / sub, symlinks=True,
                            ignore=shutil.ignore_patterns('*.o', '__pycache__'))
        source = tree / 'src/server/raft_host.c'
        text = source.read_text()
        assert text.count(old) == 1, '%s: source text found %d times' % (name, text.count(old))
        source.write_text(text.replace(old, new))
        for test in tests:
            run = subprocess.run([sys.executable, 'tests/%s.py' % test], cwd=tree, capture_output=True, text=True,
                                 timeout=300)
            why = [line for line in (run.stdout + run.stderr).splitlines() if 'Assertion' in line]
            killed = run.returncode != 0 and bool(why)  # a compile error is not a kill
            bad += not killed
            print('%-22s %-28s %s %s' % (name, test, 'KILLED' if killed else 'SURVIVED', (why or [''])[0][-90:]))
sys.exit(1 if bad else 0)
