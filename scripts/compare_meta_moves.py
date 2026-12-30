#!/usr/bin/env python3
"""Print the parent/child comparison for the metadata-library moves.

Run from the repository with the original local history. Unmatched lines are
shown as a diff with original line numbers. A moved header comment, build
edit or changed linkage is deliberately outside the equal function text.
"""
import difflib
import re
import subprocess
from collections import defaultdict

MOVES = """313b27c176 138ef8b29f 248bdeee3e f39c3203af
b0f6944373 7f32974031 356197e09b c4ffc4d033 a925278d89 602675d859
bbe302df39 d7a9ac32fe dd04c412e3 49235589a4 c3c51c78bd""".split()
# The history also changes member_store.c outside A. Check for incoming
# functions there without charging the member-mode design edits to A.
MEMBER = "b13fabf598 c12d058bd3 4d62eb7c0f 515f927cef 51e84f9b62".split()
# All relocated definitions here start at column zero, with outer braces
# on lines of their own. Do not strip comments, linkage, or literal contents.
DEFINITION = re.compile(r"^[A-Za-z_][\w *]*?\b(\w+)\([^;{}]*?\)\s*\n\{\n.*?^\}", re.M | re.S)


def git(*args):
    return subprocess.check_output(['git', *args], text=True)


def functions(rev, files):
    found = defaultdict(list)
    for path in files:
        if not path.startswith("src/server/") or not path.endswith((".c", ".h")):
            continue
        text = git('show', rev + ':' + path)
        for m in DEFINITION.finditer(text):
            name = m[1]
            found[name].append((path, text.count('\n', 0, m.start()) + 1, m[0].splitlines()))
    return found


def main():
    print('| Function | From | To | Same text |\n|---|---|---|---|')
    rest = []
    for rev in MOVES + MEMBER:
        before = rev + '^'
        changes = git('diff', '--no-renames', '--name-status', before, rev).splitlines()
        paths = [(s, f) for s, f in (line.split('\t') for line in changes)]
        old = functions(before, [p for s, p in paths if s != 'A'])
        new = functions(rev, [p for s, p in paths if s != 'D'])
        equal = defaultdict(set)
        for name in sorted(old.keys() & new.keys()):
            if rev in MEMBER and not any(p.endswith('/member_store.c') for p, _, _ in new[name]):
                continue
            if sorted(f[0] for f in old[name]) == sorted(f[0] for f in new[name]):
                continue
            if len(old[name]) != 1 or len(new[name]) != 1:
                raise ValueError(f'{rev}: ambiguous move of {name}')
            src, i, a = old[name][0]
            dst, j, b = new[name][0]
            x, y = [l.lstrip() for l in a], [l.lstrip() for l in b]
            same = ' '.join(x) == ' '.join(y)
            print(f'| {name} | {before}:{src}:{i} | {rev}:{dst}:{j} | {"yes" if same else "no"} |')
            for left, right, size in difflib.SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks():
                equal['-', src].update(range(i + left, i + left + size))
                equal['+', dst].update(range(j + right, j + right + size))
        if rev in MEMBER:
            continue
        for _, path in paths:
            pos = None
            for line in git('diff', '--no-renames', '-U0', before, rev, '--', path).splitlines():
                if line.startswith('@@ '):
                    pos = dict(zip('-+', map(int, re.findall(r'[+-](\d+)', line.split('@@')[1]))))
                elif pos is not None and line.startswith(('+', '-')):
                    side = line[0]
                    if pos[side] not in equal[side, path]:
                        rest.append(f'{rev} {path} {side}{pos[side]} {line[1:]}')
                    pos[side] += 1
    print('\nUnmatched edits, with parent (−) and child (+) line numbers. Blank edits count.\n\n```text')
    print(*rest, sep='\n')
    print('```')


if __name__ == '__main__':
    main()
