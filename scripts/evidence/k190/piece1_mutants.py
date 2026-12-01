#!/usr/bin/env python3
"""K190 piece 1: mutants of rule 1 and the devel control.

piece1_mutants.py unit             each unit mutant in turn on this tree's source, its test must fail; restored
piece1_mutants.py apply NAME TREE  apply one mutant to TREE (a copy; build it and run the live test there)
piece1_mutants.py control TREE     add to TREE (an unpacked devel) only this tree's refusal fault hook, no rule 1
"""
import subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parents[3]
MUTANTS = {  # name: (old, new, the test that must fail[, the file if not raft_host.c])
    'keep-claims': ('                host_pub_cut_units(u, 1, end);\n', '                (void)0;\n', 'tests/test_k190_cut.py'),
    'claim-at-boundary': ('                end = reach;\n', '                (void)0;\n', 'tests/test_k190_cut.py'),
    'owed-end-ignored': (' && size && !size->owed_end ?', ' && size ?', 'tests/test_k190_cut.py'),
    'no-written-end': ('crecs[c].written_len = (uint32_t)', 'crecs[c].written_len = 0 * (uint32_t)',
                       'tests/test_k188_written_end.py', 'src/client/write.c'),
    'written-len-zero-is-nothing': ('r[i].written_len && size ? r[i].written_len', 'size ? r[i].written_len',
                                    'tests/test_k190_cut.py'),
    'no-move-down': ('                            from = lo;\n', '', 'tests/test_k190_cut.py'),
    'id-without-claims': ('                hsh ^= x->cmd[i][j];\n', '                hsh ^= 0;\n',
                          'tests/test_k32_entry_count.py'),
    'refused-record-not-lost': (
        '                host_pub_cut_lose(&cut, recs[i].ino, recs[i].chunk_index, host_pub_far(&recs[i], 1, size));\n', '',
        'tests/test_k190_size_past_refused.py killed-single'),
    'refused-unit-not-lost': ('                        host_pub_cut_lose(&cut, recs[j].ino, recs[j].chunk_index, far);\n',
                              '                        (void)far;\n', 'tests/test_k190_size_past_refused.py killed-units'),
    'excuse-never': ('        if (host_pub_far_end(v[i].far, cs) > size) {\n', '        if (host_pub_far_end(v[i].far, cs) > 0) {\n',
                     'tests/test_k190_cut.py'),
    'excuse-past-size': ('        if (host_pub_far_end(v[i].far, cs) > size) {\n', '        if (host_pub_far_end(v[i].far, cs) > size && v[i].far == UINT64_MAX) {\n',
                         'tests/test_k190_cut.py'),
    'excuse-any-epoch': ('rd64be(u->cmd[i] + HOST_PUB_EPOCH_AT) != epoch || ', '', 'tests/test_k190_cut.py'),
    'excuse-any-fileid': (' || rd64be(u->cmd[i] + HOST_PUB_INODE_GEN_AT) != gen', '', 'tests/test_k190_cut.py'),
    'excuse-owed-end': ('    if (size && size->owed_end)\n        return UINT64_MAX;\n', '', 'tests/test_k190_cut.py'),
    'excuse-short-unit': ('host_pub_far(&recs[i], e - i + 1, size);', 'host_pub_far(&recs[i], 1, size);',
                          'tests/test_k190_size_past_refused.py extend-units'),
    'floor-any-epoch': ('        if (ln.fenced_epoch == row.content_epoch) /* D25, as stat() */\n', '',
                        'tests/test_meta_apply test_truncate_lazy', 'src/meta/meta_apply/attr.c'),
}


def apply(tree, name):
    old, new, _, *file = MUTANTS[name]
    path = Path(tree) / (file[0] if file else 'src/server/raft_host.c')
    text = path.read_text()
    assert text.count(old) == 1, (name, text.count(old))
    path.write_text(text.replace(old, new))


def control(tree):
    ours = (root / 'src/server/raft_host.c').read_text()
    path = Path(tree) / 'src/server/raft_host.c'
    text = path.read_text()
    assert 'host_fault_report_refuse' not in text, 'TREE already has the hook'
    a = ours.index('#if EFS_FAULTS\n/* Test-only (K190), the "every"')
    block = ours[a:ours.index('\n/* K13:', a)]
    c = ours.index('#if EFS_FAULTS\n    rc = activate ? EFS_OK : host_fault_report_refuse(rec);')
    call = ours[c:ours.index('#endif\n', c) + 7]
    m = ours.index('#if EFS_FAULTS\n                    for (uint32_t m = i; m <= e; m++)')
    mates = ours[m:ours.index('#endif\n', m) + 7]  # a refused unit's unpacked mates are resends, not new records
    lost = '                    free(u);\n                    u = NULL;\n                } else if (rc != EFS_OK) {'
    for anchor, add in ((lost, mates), ('\n/* K13: every REPORT record', '\n' + block.rstrip('\n') + '\n'),
                        ('    rc = host_pub_pack_inner(h, rec, size, hint, skip_ri, cached, session, activate,', call)):
        assert text.count(anchor) == 1, anchor
        text = text.replace(anchor, add + anchor)
    path.write_text(text)


def unit():
    alive = []
    for name, (_, _, test, *file) in MUTANTS.items():
        if 'size_past' in test or '.py' not in test:  # live cases and C tests: apply, build and run by hand
            continue
        path = root / (file[0] if file else 'src/server/raft_host.c')
        clean = path.read_bytes()
        try:
            apply(root, name)
            r = subprocess.run([sys.executable] + test.split(), cwd=root, capture_output=True, text=True, timeout=240)
        finally:
            path.write_bytes(clean)
        said = (r.stdout + r.stderr).strip().split('\n')
        # a mutant that does not compile proves nothing: the test binary must run and fail
        ran = r.returncode and not any(' error: ' in line or 'build libefs.a first' in line for line in said)
        why = next((line for line in said if 'Assertion' in line and 'CalledProcessError' not in line), said[-1])
        print(f'{name}: {test} rc={r.returncode} {"killed" if ran else "NOT KILLED"}: {why[-200:]}')
        if not ran:
            alive.append(name)
    assert not alive, alive


if __name__ == '__main__':
    if sys.argv[1] == 'unit':
        unit()
    elif sys.argv[1] == 'apply':
        apply(sys.argv[3], sys.argv[2])
    elif sys.argv[1] == 'control':
        control(sys.argv[2])
    else:
        sys.exit(__doc__)
