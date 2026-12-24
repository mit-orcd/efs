#!/usr/bin/env python3
"""The verdict of part 2 (AddressSanitizer) and part 3 (ThreadSanitizer), read per entry from the list's output.

usage: p3_judge.py OUT TREE [tsan|asan]
Passes only if every entry of TREE's list has a PASS line, except (tsan) tsan_tsd_destructor when it reported the
toolchain NOTRUN, and the entry k106_accept_starved when its red is the named K538 or K541 (named()). Neither counts
as passed; both are printed. Exit 0 passed, 1 failed (the reasons are printed).
"""
import ast
import re
import sys

ALLOWED = 'tsan_tsd_destructor'
ALLOWED_FAIL = 'test rc=3, entry reported NOTRUN'
ALLOWED_LINE = 'NOTRUN: this toolchain does not show the case'
K106 = 'k106_accept_starved'
K106_CMD = 'tests/test_k106_accept_starved.py'
HEAD = 'K106 accept starved: '
STATE = re.compile(HEAD + r'end state: all_starved: .*; members refusing 3/3 from 0 to [\d.]+ s; '
                   r'read-back: fsync\(\)ed (\d+)/(\d+) right, failed files old \d+ new \d+ other \[\]$')
CALL = re.compile(HEAD + r'failed call: (\w+) errno=(\d+) ino=(\d+) returned ([\d.]+) s after the first refused connection, '
                  r'refused-whole (yes|no), end=([\w-]+)(?: \[(.*)\])?')
ASSERT = 'AssertionError: write()/fsync()/close() failed: (start s, call, duration s, errno) '


def ended(c):
    """True when the mount's own lines, printed beside the call, show how it ended early: the PUT of that file said
    "giving up" or "failing fast"; or (commit-cut) the PUT published degraded, the COMMIT round then found 1 of 3
    durable, and a member of the object was marked down."""
    ino, end, lines = c[3], c[6], c[7] or ''
    words = {'giving-up': 'giving up', 'failing-fast': 'failing fast'}
    if end in words:
        return bool(re.search(rf'put_fragments ino={ino}\b.*{words[end]}', lines))
    need = re.search(rf'fsync ino={ino} chunk=\d+ gen=(\w+) nodes=(\d+),(\d+),(\d+) fragments=\w+: 1 of 3 durable; '
                     r'need 2 \(rc=-1\)', lines)
    return (end == 'commit-cut' and bool(need)
            and bool(re.search(rf'put_fragments ino={ino} chunk=\d+ gen={need[1]} [^|]*published degraded', lines))
            and any(n in need.groups()[1:] for n in re.findall(r'node-dial-silent: node=(\d+) marked down', lines)))


def named(text):
    """(kind, lines to print) of the entry's red, or (None, []). K538: every member refused for the whole of every failed
    call, earlier fsync()ed files read back right (more than none), failed files nothing or the written bytes, every
    failed call but a tolerated open() back 30 s or more after the first refused connection. K541: the same, but a call came back earlier, and
    the mount's own lines for that file just before show how it ended (ended()).
    shortcut: the mount logs no progress for a file, so the clock starts at the first refusal; use the progress line
    when one exists."""
    rows = text.split('\n')
    asserts = [r for r in rows if r.startswith('AssertionError')]
    state = [m for r in rows if (m := STATE.match(r))]
    if (re.search(r'Sanitizer|runtime error:', text) or text.count('Traceback (most recent call last):') != 1
            or f'{K106_CMD}"' not in text or len(asserts) != 1 or not asserts[0].startswith(ASSERT)
            or len(state) != 1 or not 0 < int(state[0][2]) == int(state[0][1])):
        return None, []
    try:
        lost = ast.literal_eval(asserts[0][len(ASSERT):])
    except (ValueError, SyntaxError):
        return None, []
    calls = [m for r in rows if (m := CALL.match(r))]
    if (not lost or not all(len(e) == 4 and e[3] == 5 for e in lost) or len([c for c in calls if c[1] != 'open']) != len(lost)
            or not all(c[2] == '5' and c[5] == 'yes' for c in calls)):
        return None, []
    held = [c for c in calls if c[1] != 'open']   # the test tolerates a failed open(): it is not on the clock
    early = [c for c in held if round(float(c[4]), 1) < 30.0]   # the 30 s bound runs from the call's start: ms either side
    if not all(ended(c) for c in early):
        return None, []
    if early:
        return 'K541', [f'K541: {c[1]}() EIO {c[4]} s after the first refused connection, ended by {c[6]}' for c in early]
    return 'K538', ['K538: failed calls back ' + ', '.join(c[4] for c in held) + ' s after the first refused connection'
                    + ''.join(f'; open() EIO at {c[4]} s, tolerated by the test' for c in calls if c[1] == 'open')]


def judge(out, names, expected, cmds=None, read_log=lambda path: ''):
    bad, passed, allowed, entry = [], set(), False, None
    failed = {}
    verdicts = []
    for line in out.splitlines():
        if line.startswith('VERDICT:'):
            verdicts.append(line)
        elif m := re.match(r'PASS (\S+) \(\d+s\)$', line):
            passed.add(m[1])
            entry = None
        elif m := re.match(r'FAIL (\S+): (.*) \(\d+s\)$', line):
            entry = m[1]
            failed[entry] = m[2]
        elif entry == ALLOWED and failed[entry] == ALLOWED_FAIL and line.startswith(ALLOWED_LINE):
            allowed = True
    kinds, notes = [], []
    for name, why in failed.items():
        if name == ALLOWED and allowed:
            continue
        logs = re.search(r'logs in ([^;)]+)', verdicts[-1]) if verdicts else None
        if name == K106 and (cmds or {}).get(name) == K106_CMD and why == 'test rc=1' and logs:
            kind, lines = named(read_log(f'{logs[1]}/{name}.out'))
            if kind:
                kinds.append(kind)
                notes += lines
                continue
        bad.append(f'{name}: {why}')
    missing = sorted(set(names) - passed - set(failed))
    if missing:
        bad.append('no result for: ' + ' '.join(missing))
    if len(set(names)) != expected:
        bad.append(f'the list has {len(set(names))} entries, expected {expected}')
    if len(passed & set(names)) + allowed + len(kinds) < expected:
        bad.append(f'{len(passed & set(names))} passed, below {expected}')
    end = rf'VERDICT: (PASS|FAIL) \({expected} run, {len(failed)} failed, '
    if len(verdicts) != 1 or not re.match(end, verdicts[0]):
        bad.append('the list did not end with a full verdict: ' + (verdicts[-1][:100] if verdicts else 'none'))
    return bad, len(passed & set(names)), allowed, kinds, notes


def read(path):
    try:
        with open(path, errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def entries(check, mode='tsan'):
    """{entry: command} of default_list_<mode> in sanitizer_check.sh, found by its name."""
    body = re.search(rf"^default_list_{mode}\(\) \{{\ncat <<'LEOF'\n(.*?)\nLEOF\n", check, re.M | re.S)[1]
    return dict(l.split('|', 1) for l in body.split('\n') if '|' in l and not l.startswith('#'))


def main(out_path, tree, mode='tsan'):
    cmds = entries(read(f'{tree}/tests/sanitizer_check.sh'), mode)
    expected = int(re.search(rf"^EXPECTED = .*'{mode}': (\d+)", read(f'{tree}/tests/sanitizer_run.py'), re.M)[1])
    part = {'asan': 'p2', 'tsan': 'p3'}[mode]
    bad, passed, allowed, kinds, notes = judge(read(out_path), list(cmds), expected, cmds, read)
    for line in bad + notes:
        print(f'{part} judge: {line}')
    known = f'{kinds.count("K538")} known red K538, {kinds.count("K541")} known red K541'
    print(f'COUNT {part}-list: {len(cmds)} entries in the list, {expected} expected')
    print(f'COUNT {part}: {passed} passed, {int(allowed)} NOTRUN by the committed list'
          f'{", " + known if kinds else ""}{", failed" if bad else ""}')
    tsd = f'{ALLOWED} NOTRUN (toolchain does not show the case)'
    if not bad and (kinds or allowed):   # one line: it becomes the end of the part's RESULT line
        print('ALLOWED ' + (f'{passed} passed, {known}' + (f', {tsd}' if allowed else '') if kinds else tsd))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
