"""Start three stopped copies with neither or just one membership anchor."""
from pathlib import Path
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from test_d173_cycle import Cycle
from store_root import store_root


def hashes(root):
    return {str(p.relative_to(root)): os.readlink(p) if p.is_symlink() else hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_symlink() or p.is_file()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prior', type=Path, help='the previous efsd to test on separate copies')
    parser.add_argument('--base', type=int, default=24345)
    parser.add_argument('--binary', choices=['efsd', 'efsd-meta'], default='efsd')
    args = parser.parse_args()
    prior = args.prior
    work = Path(tempfile.mkdtemp(prefix='anchors-', dir=store_root()))
    print('kept', work, flush=True)
    tool = work / 'anchor-copy'
    subprocess.run(['cc', '-Iinclude', 'tests/live/d173_anchor_copy.c', 'libefs.a',
                    '-pthread', '-lm', '-ldl', '-libverbs', '-o', tool], check=True)
    c = Cycle(work, args.base, binary=args.binary)
    try:
        c.bring_up()
        c.populate('held')
        c.verify()
    finally:
        c.stop_members()
    src = work / 'n1' / 'mdraft'
    failures = []
    for omit in (3, 1, 2):
        run = work / f'omit-{omit}'
        dest = run / 'mdraft'
        shutil.copytree(src, dest, symlinks=True, ignore=lambda p, ns: {'kv'} if Path(p) == src else set())
        copy = work / f'kv-copy-{omit}'
        shutil.copytree(src / 'kv', copy, symlinks=True)
        subprocess.run([tool, copy, dest / 'kv', str(omit)], check=True)
        if prior:
            previous = work / f'previous-{omit}'
            shutil.copytree(run, previous, symlinks=True)
            before = hashes(previous)
            with (work / f'previous-{omit}.log').open('x') as output:
                p = subprocess.Popen([prior, c.ep(1), previous, '--metadata-only', '--discovery-port', '0'],
                                     stdout=output, stderr=subprocess.STDOUT, env=c.env)
                try:
                    p.wait(6)
                except subprocess.TimeoutExpired:
                    p.terminate()
                    p.wait(90)
            after = hashes(previous)
            print('previous omitted', omit, 'exit', p.returncode,
                  'boot changed', before.get('mdraft/boot.bin') != after.get('mdraft/boot.bin'), flush=True)
            assert before['mdraft/boot.bin'] != after['mdraft/boot.bin'], 'expected the old boot to advance'
        before = hashes(run)
        log = work / f'start-{omit}.log'
        with log.open('x') as output:
            p = subprocess.Popen([ROOT / args.binary, c.ep(1), run, '--metadata-only', '--discovery-port', '0'],
                                 stdout=output, stderr=subprocess.STDOUT, env=c.env)
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(90)
        text = log.read_text(errors='replace')
        after = hashes(run)
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        if omit == 2:
            started = p.returncode == 0 and 'mdraft/boot.bin' in changed and 'listening on' in text
            print('omitted 2 started', started, flush=True)
            if not started:
                failures.append(omit)
            continue
        named = 'member 1' in text and 'missing membership' in text and all(
            f'group {2*i}' in text for i in range(2) if omit & (1 << i))
        print('omitted', omit, 'exit', p.returncode, 'named', named, 'changed', changed[:8], flush=True)
        if p.returncode != 1 or not named or changed or 'listening on' in text:
            failures.append(omit)
    try:
        c.bring_up()
        c.verify()
    finally:
        c.stop_members()
    assert not failures, failures
    print('D173 missing membership PASS')


if __name__ == '__main__':
    main()
