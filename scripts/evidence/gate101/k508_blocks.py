#!/usr/bin/env python3
"""The K508 line of part 7: each form of plain_full_disk.py in blocks of 10 tries until its state was reached at least
once, at most 60 tries a form. A wrong file fails at once; a form that ends at the cap is NOTRUN (tech lead).

usage: k508_blocks.py BUILD RUN HOST | --self-check. Exit 0 both forms reached with 0 wrong, 1 wrong, 3 NOTRUN.
Prints the cell's own output and one "K508 form=F tries=N reached=R wrong=W" line per form."""
import os, re, shutil, subprocess, sys
from pathlib import Path

DELAYS = '0.3 0.3 0.3 1 1 1 2 2 5 5'.split()
CAP, NEED = 60, 4 << 30


def forms(block):
    """block(form, n) -> the cell's output of one block of 10."""
    code = 0
    for form in ('stop', 'delete'):
        tries = reached = wrong = n = 0
        while not reached and not wrong and tries < CAP:
            out = block(form, n)
            print(out, end='', flush=True)
            count = re.search(r'^K508 plain: tries=(\d+) reached=(\d+) wrong=(\d+)', out, re.M)
            wrong += len(re.findall(r'^WRONG ', out, re.M))
            if not count:
                print(f'NOTRUN {form} block {n} ended without its count line', flush=True)
                break
            tries += int(count[1])
            reached += int(count[2])
            n += 1
        print(f'K508 form={form} tries={tries} reached={reached} wrong={wrong}', flush=True)
        if wrong:
            return 1
        if not reached:
            code = 3
    return code


def self_check():
    import contextlib, io

    def run(reach_at, wrong_at=None):
        seen = []

        def block(form, n):
            seen.append(form)
            w = int((form, n) == wrong_at)
            return 'WRONG try=0\n' * w + f'K508 plain: tries=10 reached={int(n == reach_at.get(form))} wrong={w} not_counted=0\n'
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = forms(block)
        return rc, seen.count('stop'), seen.count('delete'), out.getvalue()
    assert run({'stop': 0, 'delete': 2})[:3] == (0, 1, 3)
    assert run({'delete': 0})[:3] == (3, 6, 1)                       # at the cap: NOTRUN
    assert run({'stop': 3}, ('stop', 1))[:3] == (1, 2, 0)            # wrong: at once
    assert 'K508 form=stop tries=60 reached=0 wrong=0' in run({})[3]
    print('SELF-CHECK PASS')
    return 0


def main(build, run, host):
    cell = Path(__file__).resolve().parents[1] / 'k508/plain_full_disk.py'

    def block(form, n):
        for vol in ('/data1', '/data2'):
            if shutil.disk_usage(vol).free < NEED:
                return f'NOTRUN less than 4 GiB free on {vol}\n'
        return subprocess.run([sys.executable, str(cell), build, f'{run}{form[0]}{n}', host, *DELAYS],
                              env=dict(os.environ, K508_ROOM=form, K508_AFTER='0'), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, errors='replace').stdout
    return forms(block)


if __name__ == '__main__':
    sys.exit(self_check() if sys.argv[1:] == ['--self-check'] else main(*sys.argv[1:]))
