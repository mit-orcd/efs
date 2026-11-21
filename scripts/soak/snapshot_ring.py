"""Bounded observation slots for continuous monitoring, never payload storage."""
import json
import os
from pathlib import Path


def checkpoint(elapsed_minutes):
    if elapsed_minutes >= 80:
        n = int(elapsed_minutes // 80)
        return n + 4, n * 80
    due = [(i + 1, m) for i, m in enumerate((5, 10, 20, 40)) if elapsed_minutes >= m]
    return due[-1] if due else None


def save_slot(root, kind, ordinal, value, slots):
    if kind not in ('sample', 'checkpoint') or ordinal < 0 or slots <= 0:
        raise ValueError('invalid ring slot')
    path = Path(root) / f'{kind}-{ordinal % slots:04d}.json'
    try:
        previous = json.loads(path.read_text())
        if previous.get('ordinal', -1) >= ordinal:
            return False
    except FileNotFoundError:
        pass
    record = {'ordinal': ordinal, 'observation': value}
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(record))
    os.replace(tmp, path)
    return True


def record(root, elapsed_minutes, snapshot):
    if elapsed_minutes < 0:
        return
    save_slot(root, 'sample', int(elapsed_minutes // 5), snapshot, 288)
    due = checkpoint(elapsed_minutes)
    if due:
        ordinal, minute = due
        # A late observation is labelled with its actual timestamp, not backdated.
        save_slot(root, 'checkpoint', ordinal, dict(snapshot, due_minute=minute), 32)
