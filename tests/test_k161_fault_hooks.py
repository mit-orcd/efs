#!/usr/bin/env python3
"""K161: the MKDIR resolve-hold fault hook stays a fault-build-only, mkdir-only hook with a coded 5 s bound (source check; the live run is
scripts/evidence/k161/mkdir_hold_resolve.py on Linux).

The hook (EFS_FAULT_MKDIR_HOLD_RESOLVE_FILE) lets a cross-group MKDIR reply after its DECIDE COMMIT and defers the RESOLVEs. A product build
must contain none of it, only server_raft_host_mkdir may arm it, the flag must be cleared after the commit, and the early return in
host_txn_commit_ex must sit inside the EFS_FAULTS block. Mutants: each property broken in turn must fail the check."""
import re, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
SRC = (root / 'src/server/raft_host.c').read_text()


def check(s):
    """Return a list of broken properties."""
    bad = []
    def inside_faults(pos):
        """True when `pos` is in the true branch of an `#if EFS_FAULTS` (the preprocessor stack at that line)."""
        stack = []  # entries: [is_faults_condition, in_else]
        for line in s[:pos].splitlines():
            t = line.strip()
            if t.startswith(('#if', '#ifdef', '#ifndef')):
                stack.append([t == '#if EFS_FAULTS', False])
            elif t.startswith('#else') and stack:
                stack[-1][1] = True
            elif t.startswith('#endif') and stack:
                stack.pop()
        return any(f and not e for f, e in stack)
    for name in ('g_fault_mkdir_defer', 'host_fault_resolve_defer', 'host_fault_defer_run', 'EFS_FAULT_MKDIR_HOLD_RESOLVE_FILE'):
        for m in re.finditer(re.escape(name), s):
            if not inside_faults(m.start()):
                bad.append('%s used outside an EFS_FAULTS block at offset %d' % (name, m.start()))
    sets = [m.start() for m in re.finditer(r'g_fault_mkdir_defer\s*=\s*1', s)]
    clears = [m.start() for m in re.finditer(r'g_fault_mkdir_defer\s*=\s*0', s)]
    mk = s.find('void server_raft_host_mkdir(')
    nxt = s.find('\nvoid server_raft_host_', mk + 10)
    if len(sets) != 1 or not (mk < sets[0] < nxt):
        bad.append('the flag is armed outside server_raft_host_mkdir (or not exactly once)')
    if len(clears) != 1 or not sets or not (sets[0] < clears[0] < nxt):
        bad.append('the flag is not cleared right after the mkdir commit')
    if sets and clears and 'host_txn_commit(h, &t, &parts, coord, &hint)' not in s[sets[0]:clears[0]]:
        bad.append('the flag does not bracket host_txn_commit')
    m = re.search(r'static void \*host_fault_defer_run\(void \*arg\)(.*?)\n}\n', s, re.S)
    body = m.group(1) if m else ''
    if '5000000' not in body or 'now_us_() < end' not in body:
        bad.append('the hold has no coded bound')
    if body.count('host_accepting(d->h)') < 2 or body.find('host_fin_add') < body.rfind('host_accepting(d->h)'):
        bad.append('host_fin_add is not guarded by host_accepting')
    st = s.find('int server_raft_host_stop_checked(void)')
    if not (st > 0 and 'g_fault_defer_live' in s[st:st + 1500] and 'usleep' in s[st:st + 1500]):
        bad.append('server_raft_host_stop does not wait for the live holders')
    if s.count('g_fault_defer_live') < 5:
        bad.append('the live-holder counter is not maintained')
    ret = re.search(r'if \(host_fault_resolve_defer\(h, t, parts, coord\)\)\s*return EFS_OK;', s)
    if not ret:
        bad.append('host_txn_commit_ex lost the deferred-resolve return')
    else:
        f = s.find('static int host_txn_commit_ex(')
        if not (f < ret.start() < s.find('host_command_cohort_begin(&cohort,h);', f)):
            bad.append('the deferred return is not before the RESOLVE batch')
        if s.find('host_txn_fault_barrier(h, parts, "commit");', f) > ret.start():
            bad.append('the deferred return precedes the DECIDE (it must follow a durable COMMIT)')
    return bad


bad = check(SRC)
assert not bad, bad
mutants = {
    'flag set where the clear was': (SRC.replace('g_fault_mkdir_defer = 0;', 'g_fault_mkdir_defer = 1;', 1), 'exactly once'),
    'flag never cleared': (SRC.replace('            g_fault_mkdir_defer = 0;\n', '', 1), 'cleared'),
    'return before the decision': (SRC.replace('    if (host_fault_resolve_defer(h, t, parts, coord))\n        return EFS_OK;\n', '', 1)
                                   .replace('    n = 0;\n#if EFS_FAULTS\n    if (rc == EFS_OK && dcmd)',
                                            '    n = 0;\n    if (host_fault_resolve_defer(h, t, parts, coord))\n        return EFS_OK;\n#if EFS_FAULTS\n    if (rc == EFS_OK && dcmd)', 1), 'precedes the DECIDE'),
    'bound removed': (SRC.replace('access(gate, F_OK) == 0 && now_us_() < end)\n        usleep(1000);\n    fprintf(stderr, "host-fault: EFS_FAULT_MKDIR', 'access(gate, F_OK) == 0)\n        usleep(1000);\n    fprintf(stderr, "host-fault: EFS_FAULT_MKDIR', 1), 'coded bound'),
    'finisher not guarded': (SRC.replace('    if (host_accepting(d->h))\n        host_fin_add(d->h, &d->t', '    host_fin_add(d->h, &d->t', 1), 'guarded'),
    'stop does not wait': (SRC.replace('    while (__atomic_load_n(&g_fault_defer_live, __ATOMIC_ACQUIRE))\n        usleep(1000);\n', '', 1), 'live holders'),
    'hook outside the fault guard': (SRC.replace('#if EFS_FAULTS\n/* K161 test hook (EFS_FAULTS builds only)', '#if 1\n/* K161 test hook (EFS_FAULTS builds only)', 1), 'outside an EFS_FAULTS'),
}
for why, (text, want) in mutants.items():
    assert text != SRC, 'mutant did not apply: ' + why
    got = check(text)
    assert any(want in g for g in got), 'mutant survives: %s (%s)' % (why, got)
print('K161 fault hooks: the MKDIR resolve hold is fault-only, mkdir-only and bracketed; %d mutants killed PASS' % len(mutants))
