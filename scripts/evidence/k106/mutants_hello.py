#!/usr/bin/env python3
"""python3 mutants_hello.py <tree>: every mutant of the K106 (b) change in src/client/node_cache.c (one silent
declaration marks the member, the probe asks while it stays silent, the queued-reply and full-backlog rules, and the
member that answers its held connections and takes no new one) must fail its unit tests. Works on copies of tests/, include/ and src/ under a temporary directory. Linux (the waiter-cut
scenarios use unnamed semaphores). Exit 0 when the unchanged source passes and every mutant is killed."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
W = 'tests/test_node_waiter_cut.py'
TESTS = [[W, c] for c in ('dial_marks', 'dial_all_threads', 'dial_first', 'dial_deadline', 'dial_cut', 'dial_marked',
                          'dial_answered', 'dial_answered_silent', 'halted', 'dial_cuts_waits', 'answers_dial',
                          'answers_exchange', 'answers_probe')] + \
    [['tests/test_node_probe_exchange.py'], ['tests/test_conn_checkout_budget.py'], ['tests/test_node_reprobe.py']]
MUTANTS = {
    'dial: queued reply counts as silence': (' &&\n                                                     !node_reply_queued(fd)));', '));'),
    'exchange: queued reply counts as silence': (' && !node_reply_queued(fd);', ' && (!node_reply_queued(fd) || 1);'),
    'backlog rule left out': ('        silent = 1;\n    if (ok)', '        silent = 0;\n    if (ok)'),
    'backlog: a member never seen mute': ('unconnected && g_client.node_mute[idx] && ', 'unconnected && '),
    'backlog: an unmarked member': (' && g_client.node_down_until_ms[idx] > 0)\n        silent = 1;', ')\n        silent = 1;'),
    'backlog: any quick time-out': ('monotonic_ms() - from >= EFS_CONNECT_TIMEOUT_SEC * 1000;', 'monotonic_ms() >= from;'),
    'backlog: the caller\'s deadline': ('unconnected = local_bound && ', 'unconnected = '),
    'probe asks once': ('            continue;\n        }\n        break; /* conn_lock held */', '            pthread_mutex_lock(&g_client.conn_lock[p->idx]);\n        }\n        break; /* conn_lock held */'),
    'probe ignores a cleared mark': (' &&\n                   (g_client.node_down_until_ms[p->idx] > 0 ||\n                    '
                                     '(g_client.node_noaccept[p->idx] && !NODE_ANSWERED_SINCE(p->idx, p->from)))) {', ') {'),
    'mark ends no wait': ('            *waits += node_cut_slot_locked(idx, s, g_client.conn[idx][s]->fd);', '            (void)waits;'),
    'mark ends an uncuttable conn': ('else if (g_client.conn_wait[idx][s] == 1 && g_client.conn[idx][s])', 'else if (g_client.conn[idx][s])'),
    'answers: a dial marks anyway': ('NODE_ANSWERED_SINCE(idx, dial_from)) {', 'NODE_ANSWERED_SINCE(idx, dial_from) && 0) {'),
    'answers: an exchange marks anyway': ('NODE_ANSWERED_SINCE(idx, asked)) {', 'NODE_ANSWERED_SINCE(idx, asked) && 0) {'),
    'answers: an older reply counts for a dial': ('NODE_ANSWERED_SINCE(idx, dial_from)', 'NODE_ANSWERED_SINCE(idx, dial_from - 100000)'),
    'answers: an older reply counts for an exchange': ('NODE_ANSWERED_SINCE(idx, asked)', 'NODE_ANSWERED_SINCE(idx, asked - 100000)'),
    'answers: a checkout still dials': ('if (noaccept && !g_client.conn[idx][s]) {', 'if (noaccept && 0) {'),
    'answers: none held, no dial': ('                free_slot = empty;', '                (void)empty;'),
    'answers: a checkout starts no probe': ('            node_probe_maybe_start(idx, now); /* its answered hello ends the state */\n', ''),
    'answers: an answered dial keeps the state': ('            g_client.node_mute[idx] = g_client.node_noaccept[idx] = 0;\n            g_client.node_fail',
                                                  '            g_client.node_mute[idx] = 0;\n            g_client.node_fail'),
    'answers: an answered exchange keeps the state': ('    if (ok)\n        g_client.node_mute[idx] = g_client.node_noaccept[idx] = 0;',
                                                      '    if (ok)\n        g_client.node_mute[idx] = 0;'),
    'answers: a silent probe never marks': (' ||\n                    (g_client.node_noaccept[p->idx] && !NODE_ANSWERED_SINCE(p->idx, p->from))', ''),
    'answers: a probe marks despite a reply': (' && !NODE_ANSWERED_SINCE(p->idx, p->from)', ''),
    'answers: note_ok stamps nothing': ('    efs_client_node_note_reply(node_id);\n', ''),
    'a queued checkout marks': ('whole = silent && !cut && !waited;', 'whole = silent && !cut && (!waited || 1);'),
    'a cut dial marks': ('whole = silent && !cut && !waited;', 'whole = silent && (!cut || 1) && !waited;'),
    'a silent dial only counts (devel)': ('whole = silent && !cut && !waited;', 'whole = silent && !cut && !waited && 0;'),
    'mark starts no probe': ('    node_probe_maybe_start(idx, now);\n    return newly;', '    return newly;'),
    'mark ends no dial': ('            *dials += node_cut_slot_locked(idx, s, g_client.conn_dial_fd[idx][s] - 1);', '            (void)dials;'),
    "dial: the caller's deadline": ('(cut || (!caller_bound && ', '(cut || ('),
}


def run(d):
    for t in TESTS:
        try:
            q = subprocess.run([sys.executable, str(Path(d) / t[0])] + t[1:], capture_output=True, text=True, timeout=200)
        except subprocess.TimeoutExpired:
            return ' '.join(t) + ': timed out'
        if q.returncode:
            lines = q.stderr.splitlines()
            broken = [x for x in lines if 'error:' in x and '.c:' in x]
            if broken:  # a mutant that does not compile proves nothing
                return 'DOES NOT COMPILE ' + ' '.join(t) + ': ' + broken[0]
            why = [x for x in lines if 'Assertion' in x] or [x for x in lines if 'ssert' in x] or [q.stderr[-300:]]
            return ' '.join(t) + ': ' + why[-1]
    return ''


ok = True
for name, change in [('unchanged', None)] + list(MUTANTS.items()):
    with tempfile.TemporaryDirectory(prefix='efs-k106-mut-', dir=os.environ.get('TMPDIR')) as d:
        for sub in ('tests', 'include', 'src'):
            shutil.copytree(tree / sub, Path(d) / sub, symlinks=True,
                            ignore=shutil.ignore_patterns('*.o', '__pycache__'))
        if change:
            p = Path(d) / 'src/client/node_cache.c'
            s = p.read_text()
            assert s.count(change[0]) == 1, name
            p.write_text(s.replace(*change))
        why = run(d)
        if change:
            killed = bool(why) and not why.startswith('DOES NOT COMPILE')
            ok &= killed
            print(f"mutant {name}: {'killed ' + why[:260] if killed else why[:260] or 'SURVIVED'}", flush=True)
        else:
            ok &= not why
            print(f"unchanged source: {'FAIL ' + why if why else 'PASS'}", flush=True)
print('MUTANTS', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
