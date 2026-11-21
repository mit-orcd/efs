#!/usr/bin/env python3
"""Compact final evidence and allowlisted pruning after fresh closure checks."""
import hashlib
import json
import os
from pathlib import Path
import shutil

RAW_DIRS = ('store', 'bin', 'build', 'tmp')
BINARIES = ('efsd', 'efs-fuse', 'efs-mgmt')
ERROR_KEYS = ('flush-prepare-fail', 'write-admission-fail', 'symlink-fail', 'dcache-pressure', 'report-slot-timeout',
              'report-sync-fail', 'outcome=unknown', 'UNMOUNT DATA LOSS', 'force-discard')


def save_receipt(path, value):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w') as f:
        json.dump(value, f, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('binary is not a regular owned file')
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def compact_json(root, name):
    path = root / name
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > 1048576:
        raise ValueError('invalid compact receipt')
    return json.loads(path.read_text())


def checked_root(root):
    root = Path(root)
    if root.is_symlink() or root.resolve() != root:
        raise ValueError('noncanonical owned root')
    return root


def collect(root, source, names, verify):
    root = checked_root(root)
    inventory = verify()  # must raise if any owned mount/process/unit is live
    hashes = {name: digest(root/'bin'/name) for name in BINARIES}
    manifest = compact_json(root, 'run.json')
    if manifest['source'] != source or manifest['remote_root'] != str(root) or manifest['binaries'] != hashes:
        raise ValueError('final binary/manifest mismatch')
    errors = []
    for name in names:
        for suffix in ('.log', '.previous.log'):
            path = root/(name+suffix)
            if path.exists():
                if path.is_symlink() or path.stat().st_size > 1048576:
                    raise ValueError('unbounded or foreign log')
                with path.open(errors='replace') as f:
                    for line in f:
                        if any(key in line for key in ERROR_KEYS):
                            errors.append(line[:600].rstrip())
                            errors = errors[-64:]
    store_bytes = 0
    for base, dirs, files in os.walk(root/'store', followlinks=False):
        for name in files:
            path = Path(base)/name
            store_bytes += path.lstat().st_size
    exits = {}
    for name in names:
        path = root/(name+'.exit')
        if path.exists():
            if path.is_symlink() or path.stat().st_size > 100:
                raise ValueError('invalid exit receipt')
            exits[path.name] = path.read_text()
    return dict(closed=True, source=source, remote_root=str(root), inventory=inventory,
                binaries=hashes, workload=compact_json(root,'workload/status.json'),
                coverage=compact_json(root,'coverage-state.json'), exits=exits,
                error_lines=errors, space=dict(store_bytes=store_bytes,
                    data_free=shutil.disk_usage(root).free, os_free=shutil.disk_usage('/').free))


def prune(root, source, names, receipt, verify):
    root = checked_root(root)
    if receipt.get('closed') is not True or receipt.get('source') != source or receipt.get('remote_root') != str(root):
        raise ValueError('foreign or incomplete final receipt')
    manifest = compact_json(root,'run.json')
    if manifest['source'] != source or manifest['remote_root'] != str(root) or manifest['binaries'] != receipt.get('binaries'):
        raise ValueError('pruning manifest mismatch')
    verify()  # never trust a prior CLOSED snapshot as current ownership proof
    saved = root/'final-receipt.json'
    if saved.exists():
        if compact_json(root,'final-receipt.json') != receipt:
            raise ValueError('conflicting final receipt')
    else:
        # All binaries must still exist on first entry. Later entries can resume
        # partial pruning using the persisted receipt, never fabricate hashes.
        if {n: digest(root/'bin'/n) for n in BINARIES} != receipt['binaries']:
            raise ValueError('binary changed after collection')
        save_receipt(saved, receipt)
    targets = [root/n for n in RAW_DIRS]
    targets += [root/(n+s) for n in names for s in ('.log','.previous.log')]
    if isinstance(manifest.get('diagnostic'), dict) and manifest['diagnostic'].get('mode') == 'put-attribution':
        targets.append(root/'put-phase.map')
    # Refuse unexpected symlinks before deleting any allowlisted target.
    if any(p.is_symlink() for p in targets):
        raise ValueError('raw target is a symlink')
    removed = []
    for path in targets:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
        removed.append(path.name)
    verify()
    if any(p.exists() or p.is_symlink() for p in targets):
        raise ValueError('raw target remains')
    result = dict(source=source, remote_root=str(root), pruned=True,
                  removed=removed, data_free=shutil.disk_usage(root).free)
    save_receipt(root/'PRUNED.json', result)
    return result
