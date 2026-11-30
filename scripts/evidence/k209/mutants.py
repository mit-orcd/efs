#!/usr/bin/env python3
"""python3 mutants.py TREE

K209: each condition of the late-PREPARE rule in efs_meta_apply_publication_stage, broken one at a time in a copy of
TREE, must fail tests/test_pub_stage.c. TREE needs libefs.a (`make libefs.a`). The unmodified tree is checked first.
One line per mutant: `killed`, `SURVIVED` or `NOCOMPILE` (which proves nothing). Exit 1 unless every mutant is killed
and every mutation text is found exactly once.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

PS = 'src/meta/meta_apply/pub_stage.c'
BUILD = ('{cc} -std=gnu11 -O1 -D_GNU_SOURCE -Iinclude -Isrc/common -pthread tests/test_pub_stage.c ' + PS +
         ' {lib} -lm -ldl -o ps.bin && ./ps.bin')
PUBLISHED = 'if (state == EFS_PUT_TICKET_PUBLISHED)'
PEEK = ('struct efs_put_ticket e;\n    uint32_t es = 0;\n    int done = efs_put_ticket_from_pub(&p, &e) == EFS_OK && '
        'efs_put_ticket_state(kv, &e, &es) == EFS_OK && es == EFS_PUT_TICKET_PUBLISHED;\n    ')
ACCEPT = ('rc = efs_session_accept(kv, shard, session.client_uuid, session.session_epoch);\n'
          '    if (rc != EFS_OK)\n        return rc;')
LOOKUP = 'rc = efs_kv_get(kv, sk, sizeof(sk), have, &hl);\n    if (rc == EFS_OK) {'
M = [
    ('no ticket is read', 'rc = efs_put_ticket_state(kv, &tk, &state);', '(void)0;'),
    ('a published record is staged', PUBLISHED, 'if (0)'),
    ('a retired record is staged', 'if (state == EFS_PUT_TICKET_RETIRED) {', 'if (0) {'),
    ('a retired held record is STALE', 'if (rc == 1)\n            return EFS_OK;', 'if (rc == 1)\n            return EFS_ERR_STALE;'),
    ('a retired record not held is OK', '? EFS_ERR_STALE : rc;', '? EFS_OK : rc;'),
    ('no chunk row is not STALE', 'rc == 0 || rc == EFS_ERR_NOT_FOUND ?', 'rc == 0 ?'),
    ('a span is looked up as an image', 'p.delta_off, p.delta_len, NULL);', '0, 0, NULL);'),
    ('anything not ADMITTED is OK', PUBLISHED,
     'if (state != EFS_PUT_TICKET_ADMITTED && state != EFS_PUT_TICKET_RETIRED)'),
    ('a rejected record is OK', PUBLISHED, 'if (state == EFS_PUT_TICKET_PUBLISHED || state == EFS_PUT_TICKET_REJECTED)'),
    ('the ticket answers before the session', ACCEPT,
     PEEK + ACCEPT.replace('if (rc != EFS_OK)', 'if (rc != EFS_OK && !done)')),
    ('the ticket answers before the stage', LOOKUP, PEEK + 'if (done)\n        return EFS_OK;\n    ' + LOOKUP),
    ('a ticket read error is ignored', 'if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND && rc != EFS_ERR_INVAL)', 'if (0)'),
    ('a record naming no ticket is not judged', ' && rc != EFS_ERR_INVAL)', ')'),
]


def main():
    tree = Path(sys.argv[1]).resolve()
    work = Path(tempfile.mkdtemp(prefix='efs-k209-mutants-', dir=os.environ.get('TMPDIR'))) / 'tree'
    for d in ('src', 'include', 'tests', 'deps/blake3'):
        shutil.copytree(tree / d, work / d)
    # A mutant must fail the test's assertions, not the compile.
    cc = os.environ.get('CC', 'cc') + ' -Wno-unused-variable -Wno-misleading-indentation'
    cmd = BUILD.format(cc=cc, lib=os.environ.get('EFS_LIB', str(tree / 'libefs.a')))

    def run():
        r = subprocess.run(cmd, shell=True, cwd=work, timeout=120, errors='replace', stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT)
        return r.returncode, bool(re.search(r'\.[ch]:\d+:\d+: (fatal )?error:', r.stdout))

    assert run()[0] == 0, 'the unmodified tree fails'
    bad = 0
    for what, old, new in M:
        text = (work / PS).read_text()
        if text.count(old) != 1:
            print('NOT FOUND (%d): %s' % (text.count(old), what))
            bad += 1
            continue
        (work / PS).write_text(text.replace(old, new))
        rc, refused = run()
        (work / PS).write_text(text)
        verdict = 'NOCOMPILE' if refused else 'killed' if rc else 'SURVIVED'
        print('%-9s %s' % (verdict, what), flush=True)
        bad += verdict != 'killed'
    print('mutants: %d, not killed %d' % (len(M), bad))
    shutil.rmtree(work.parent)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
