#!/usr/bin/env python3
"""K165 source-order test with mutants (no host needed). The rename handler pins the victim before any other PREPARE
and drops every part when the pin is refused; it holds the pin until the decision; a REPORT refused BUSY at phase
`wait` waits for the group's next apply and reruns. Each mutant must be refused by the same assertions:
no pin, pin released early, pin never released on refusal, no REPORT wait."""
import pathlib, re, sys

SRC = (pathlib.Path(__file__).resolve().parents[1] / 'src/server/raft_host.c').read_text()


def body(s, head):
    i = s.index(head)
    return s[i:s.index('\n}\n', i)]


def check(s):
    r = body(s, '\nvoid server_raft_host_rename_at(')
    a = r.index('host_ug_txid(')
    p = r.index('host_ug_pin_victim(')
    q = r.index('host_ug_pin(h, &ug')
    prep = r.index('host_rename_txn_prepare(')  # the first PREPARE (txnbatch: the helper proposes them all)
    assert a < p < q < prep, 'txid, victim pin, other-group lanes, then the first PREPARE'
    blk = r[p - 200:r.index('#if EFS_FAULTS', q)]
    m = re.search(r'if \(rc != EFS_OK\) \{\s*\(void\)host_drop_parts\(h, &t, &parts, &hint\);\s*goto rename_done;', blk)
    assert m, 'a refused pin drops every part and leaves'
    assert blk.count('host_drop_parts') == 1, 'nothing releases the pin before the decision'
    assert r.count('host_drop_parts') == 3, 'pin refusal, PREPARE failure, commit-guard failure: the only releases'
    w = body(s, '\nvoid server_raft_host_report(')
    assert w.count('host_report_once(') == 3, 'run once, repack after a shrink (K121), rerun the identical request'
    assert 'while (h && recs && count && out->status == EFS_INODE_RPC_BUSY &&' in w, 'the wait loop runs on BUSY'
    assert 'host_wait_applied(' in w and '"wait"' in w and 'HOST_READ_TRIES' in w, 'bounded wait on the apply, phase wait'


check(SRC)
muts = {
    'no pin': lambda s: s.replace('rc = host_ug_pin_victim(', 'rc = EFS_OK; (void)(', 1).replace('xput ? &nd : NULL, &hint);', 'xput ? &nd : NULL, &hint));', 1),
    'pin released early': lambda s: s.replace('if (rc == EFS_OK && ug.plan->npins)\n                rc = host_ug_pin(h, &ug, &hint);',
                                              'if (rc == EFS_OK && ug.plan->npins)\n                rc = host_ug_pin(h, &ug, &hint);\n            (void)host_drop_parts(h, &t, &parts, &hint);', 1),
    'pin never released on refusal': lambda s: s.replace('            if (rc != EFS_OK) {\n                (void)host_drop_parts(h, &t, &parts, &hint);\n                goto rename_done;',
                                                         '            if (rc != EFS_OK) {\n                goto rename_done;', 1),
    'no REPORT wait': lambda s: s.replace('    while (h && recs && count && out->status == EFS_INODE_RPC_BUSY &&', '    while (0 && h && recs && count && out->status == EFS_INODE_RPC_BUSY &&', 1),
}
for name, f in muts.items():
    m = f(SRC)
    assert m != SRC, name + ': mutation did not apply'
    try:
        check(m)
    except (AssertionError, ValueError):
        continue
    sys.exit('mutant survived: ' + name)
print('k165 pin source: order, release rules and REPORT wait hold; 4 mutants killed PASS')
