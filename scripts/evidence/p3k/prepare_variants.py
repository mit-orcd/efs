#!/usr/bin/env python3
"""Prepare private detached source trees; no build, launch, or runtime knobs."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import subprocess

BASE = '620c46c37f0cb21aaaa39c6f842ff569ec81ca70'
SOURCE = 'src/server/store.c'
OLD = 'static uint64_t put_sync_window_ms = 200, put_sync_window_bytes = 256ull << 20;'
ROOT = Path(__file__).resolve().parents[3]

def git(*args, cwd=ROOT):
    return subprocess.check_output(['git', *args], cwd=cwd)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path, help='new, nonexistent directory')
    args = parser.parse_args()
    dest = args.destination.resolve()
    if dest.exists():
        parser.error('destination must not exist; existing resources are never replaced')
    source = git('show', f'{BASE}:{SOURCE}').decode()
    if source.count(OLD) != 1:
        raise SystemExit('FAIL: expected constant declaration missing or ambiguous')
    dest.mkdir(parents=True)
    rows = []
    for window in (50, 200, 1000):
        new = OLD.replace('= 200,', f'= {window},')
        changed = source.replace(OLD, new)
        # Exact inverse proves every other source byte remains unchanged.
        if changed.replace(new, OLD) != source or changed.count(new) != 1:
            raise SystemExit('FAIL: variant changes more than the selected constant')
        patch = ''.join(difflib.unified_diff(source.splitlines(True), changed.splitlines(True),
                     fromfile='a/' + SOURCE, tofile='b/' + SOURCE))
        patch_path = dest / f'{window}ms.patch'
        patch_path.write_text(patch)
        tree = dest / f'{window}ms'
        git('worktree', 'add', '--detach', str(tree), BASE)
        if patch:
            git('apply', '--check', str(patch_path), cwd=tree)
            git('apply', str(patch_path), cwd=tree)
        git('diff', '--check', cwd=tree)
        names = git('diff', '--name-only', BASE, cwd=tree).decode().splitlines()
        expected = [] if window == 200 else [SOURCE]
        if names != expected or (tree / SOURCE).read_text() != changed:
            raise SystemExit('FAIL: unexpected source differences')
        if git('ls-files', '--others', '--exclude-standard', cwd=tree).strip():
            raise SystemExit('FAIL: unexpected untracked files')
        rows.append({'window_ms': window, 'base': BASE, 'tree': str(tree),
                     'patch_sha256': sha(patch.encode()), 'store_sha256': sha(changed.encode()),
                     'changed_paths': names, 'static_invariants': 'PASS',
                     'build': 'NOTRUN', 'measurement': 'NOTRUN'})
    (dest / 'manifest.json').write_text(json.dumps(rows, indent=2) + '\n')
    print(json.dumps(rows, indent=2))

if __name__ == '__main__':
    main()
