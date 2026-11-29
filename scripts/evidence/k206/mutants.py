#!/usr/bin/env python3
"""K206 mutants: each broken copy of the rule or of a call site must make tests/test_k206_namespace_size.py fail.
Run from the repository root: python3 scripts/evidence/k206/mutants.py   (exit 0: all killed)"""
import os, subprocess, sys, tempfile
from pathlib import Path

root = Path.cwd()
META, OPS = 'src/meta/metadata.c', 'src/client/ops.c'
GATE = 'if (S_ISREG(row.mode) && efs_export_get_inode(ex, row.ino, &held) == EFS_OK) {'
CALL = '        efs_export_upsert_namespace(&g_client.export, &out);\n    }\n'
OLD = '        efs_export_upsert_inode(&g_client.export, &out);\n    }\n'
# name: (file, text, replacement, which occurrence)
MUTANTS = {
    'size-from-reply': (META, '        row.size = held.size;\n', '', 0),
    'mtime-from-reply': (META, '        row.mtime = held.mtime;\n', '', 0),
    'mtime-nsec-from-reply': (META, '        row.mtime_nsec = held.mtime_nsec;\n', '', 0),
    'epoch-from-reply': (META, '        row.content_epoch = held.content_epoch;\n', '', 0),
    'never-keep': (META, GATE, 'if (0 && efs_export_get_inode(ex, row.ino, &held) == EFS_OK) {', 0),
    'keep-for-directories': (META, GATE, 'if (efs_export_get_inode(ex, row.ino, &held) == EFS_OK) {', 0),
    'keep-without-row': (META, GATE, '(void)efs_export_get_inode(ex, row.ino, &held);\n    if (S_ISREG(row.mode)) {', 0),
    'binding-not-from-reply': (META, 'return efs_export_upsert_inode(ex, &row);',
                               'if (S_ISREG(row.mode) && efs_export_get_inode(ex, row.ino, &held) == EFS_OK) row = held;\n'
                               '    return efs_export_upsert_inode(ex, &row);', 0),
    'rename-site-old': (OPS, CALL, OLD, 0),
    'link-site-old': (OPS, CALL, OLD, 1),
}

survived = []
for name, (path, text, new, which) in MUTANTS.items():
    source = (root / path).read_text()
    parts = source.split(text)
    assert len(parts) > which + 1, name + ': text not found'
    assert path != META or len(parts) == 2, name + ': text not unique'
    broken = text.join(parts[:which + 1]) + new + text.join(parts[which + 1:])
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / Path(path).name
        copy.write_text(broken)
        env = dict(os.environ, **{'META_SOURCE' if path == META else 'OPS_SOURCE': str(copy)})
        r = subprocess.run([sys.executable, 'tests/test_k206_namespace_size.py'], env=env, capture_output=True, text=True)
    cells = [line.split('  ')[0] for line in r.stdout.splitlines() if ' FAIL ' in line or line.startswith('FAIL ')]
    killed = r.returncode != 0 and 'K206 namespace size: FAIL' in r.stdout
    print('%-24s %s %s' % (name, 'killed' if killed else 'SURVIVED' if r.returncode == 0 else 'BROKEN',
                           '; '.join(cells)[:150]), flush=True)
    # a failed build or a crash is not a kill
    if not killed:
        survived.append(name)
        print(r.stderr[-1500:])
print('K206 mutants: %d of %d killed' % (len(MUTANTS) - len(survived), len(MUTANTS)))
sys.exit(bool(survived))
