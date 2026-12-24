#!/usr/bin/env python3
"""Part 3's verdict, read per entry from the ThreadSanitizer list's output (freeze page, wave 1950).

usage: p3_judge.py TSAN_OUT TREE
Passes only if every entry of TREE's tsan list has a PASS line, except tsan_tsd_destructor when it reported the
toolchain NOTRUN; that one is printed. Exit 0 passed, 1 failed (the reasons are printed).
"""
import re
import sys

ALLOWED = 'tsan_tsd_destructor'
ALLOWED_FAIL = 'test rc=3, entry reported NOTRUN'
ALLOWED_LINE = 'NOTRUN: this toolchain does not show the case'


def judge(out, names, expected):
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
    for name, why in failed.items():
        if not (name == ALLOWED and allowed):
            bad.append(f'{name}: {why}')
    missing = sorted(set(names) - passed - set(failed))
    if missing:
        bad.append('no result for: ' + ' '.join(missing))
    if len(set(names)) != expected:
        bad.append(f'the list has {len(set(names))} entries, expected {expected}')
    if len(passed & set(names)) + allowed < expected:
        bad.append(f'{len(passed & set(names))} passed, below {expected}')
    end = rf'VERDICT: (PASS|FAIL) \({expected} run, {len(failed)} failed, '
    if len(verdicts) != 1 or not re.match(end, verdicts[0]):
        bad.append('the list did not end with a full verdict: ' + (verdicts[-1][:100] if verdicts else 'none'))
    return bad, len(passed & set(names)), allowed


def tsan_names(check):
    """The entries of default_list_tsan in sanitizer_check.sh, found by its name."""
    body = re.search(r"^default_list_tsan\(\) \{\ncat <<'LEOF'\n(.*?)\nLEOF\n", check, re.M | re.S)[1]
    return [l.split('|')[0] for l in body.split('\n') if '|' in l and not l.startswith('#')]


def main(out_path, tree):
    names = tsan_names(open(f'{tree}/tests/sanitizer_check.sh').read())
    expected = int(re.search(r"^EXPECTED = .*'tsan': (\d+)", open(f'{tree}/tests/sanitizer_run.py').read(), re.M)[1])
    bad, passed, allowed = judge(open(out_path, errors='replace').read(), names, expected)
    for b in bad:
        print('p3 judge: ' + b)
    print(f'COUNT p3: {passed} passed, {int(allowed)} NOTRUN by the committed list{", failed" if bad else ""}')
    if allowed and not bad:
        print(f'ALLOWED {ALLOWED} NOTRUN (toolchain does not show the case)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
