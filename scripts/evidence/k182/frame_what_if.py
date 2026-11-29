#!/usr/bin/env python3
"""K182: what a frame becomes when one helper is forced into, or kept out of, its callers.

usage: [CC=gcc] frame_what_if.py TREE inline|noinline FUNCTION HELPER...      (Linux, gcc)

Compiles TREE/src/server/raft_host.c with the Makefile's flags once as it is, once per HELPER with
__attribute__((always_inline)) or ((noinline)) on that helper only, and once with the attribute on all of them,
and prints FUNCTION's frame and the helper's own. HELPER must be a static function defined in that file.
"""
import os
import re
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

root, mode, fn, helpers = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3], sys.argv[4:]
assert mode in ('inline', 'noinline')
made = subprocess.run(['make', '-s', '-f', 'Makefile', '-f', '-', 'print-flags'], cwd=root, capture_output=True, text=True,
                      input='print-flags:\n\t@:\n$(info $(CC))\n$(info $(CFLAGS) $(INCLUDES))\n', check=True)
cc_line, flag_line = made.stdout.strip().split('\n', 1)
cc, flags = shlex.split(os.environ.get('CC') or cc_line), shlex.split(flag_line)
src = root / 'src/server/raft_host.c'
text = src.read_text()


def attribute(t, helper):
    # the definition: the first "static ... helper(" at a line start that a body follows, not a prototype
    for m in re.finditer(r'^(?:__attribute__\(\(noinline\)\)\s*)?static (?:inline )?([^;{}()=]*?\b%s\()' % helper, t, re.M):
        end = re.compile(r'[;{]').search(t, m.end())
        if end and end.group(0) == '{':
            new = 'static inline __attribute__((always_inline)) ' if mode == 'inline' else '__attribute__((noinline)) static '
            return t[:m.start()] + new + m.group(1) + t[m.end():]
    raise SystemExit('no definition of ' + helper)


def frames(chosen):
    t = text
    for helper in chosen:
        t = attribute(t, helper)
    with tempfile.TemporaryDirectory(prefix='efs-k182-') as d:
        c = Path(d) / 'raft_host.c'
        c.write_text(t)
        r = subprocess.run(cc + flags + ['-fstack-usage', '-I' + str(src.parent), '-c', str(c), '-o', str(c.with_suffix('.o'))],
                           cwd=root, capture_output=True, text=True)
        if r.returncode:
            return None
        out = {}
        for line in c.with_suffix('.su').read_text().splitlines():
            name, n, _ = line.split('\t')
            name = name.split(':')[-1].split('.')[0]
            out[name] = max(int(n), out.get(name, 0))
        return out


runs = [[], *([h] for h in helpers)] + ([helpers] if len(helpers) > 1 else [])
print('compiler:', subprocess.run(cc + ['--version'], capture_output=True, text=True).stdout.split('\n')[0])
with ThreadPoolExecutor(4) as ex:
    for chosen, out in zip(runs, ex.map(frames, runs)):
        what = 'nothing' if not chosen else chosen[0] if len(chosen) == 1 else 'all %d' % len(chosen)
        if out is None:
            print(f'{fn} {mode} {what}: compile failed')
            continue
        own = f' (own frame {out.get(chosen[0], "none")})' if len(chosen) == 1 else ''
        print(f'{fn} {mode} {what}: {out[fn]}{own}')
