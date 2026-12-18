"""Validate one externally pinned, unfiltered K122 attempt history. See README.md."""
import argparse
import hashlib
import json
import re
from pathlib import Path

BASE = 'python3 tests/test_k122_same_chunk.py'
SHAPES = {'whole': ('whole', 250, 1, 131072), 'multi8': ('multi', 60, 8, 1048576)}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON key')
    return obj


def passed(output, mode):
    """Only the driver's complete success transcript can count."""
    label, count, limit, size = SHAPES[mode]
    lines = output.splitlines()
    if len(lines) != 4 or lines[3] != 'replicas identical: PASS':
        return False
    summary = re.fullmatch(
        rf'writers=4 mode={label} elapsed=[0-9]+\.[0-9]s ops/s=[0-9]+\.[0-9] '
        rf'EIO=0 other_errors=0 longest=([0-9]+\.[0-9]{{2}})s min_acked={count}', lines[0])
    timing = re.fullmatch(
        rf'longest call ([0-9]+\.[0-9]{{2}})s, bound {limit}\.00s '
        r'\(tag\+pwrite\+fsync or close timing only\): PASS', lines[1])
    content = re.fullmatch(
        rf'final content check: PASS \(tags \[\([0-3], ([1-9][0-9]{{0,2}})\)\], {size} bytes\)', lines[2])
    # The call maximum includes close, the summary maximum does not.
    return bool(summary and timing and content and int(content[1]) <= count
                and float(summary[1]) <= float(timing[1]) <= limit)


def check(raw, *, sha256, mode, source, build, host, first, last):
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError('history digest mismatch')
    if (mode not in SHAPES or not re.fullmatch('[0-9a-f]{40}', source)
            or not build.strip() or not host.strip() or first < 1 or last - first < 2):
        raise ValueError('invalid target or interval')
    doc = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(doc, dict) or doc.get('unfiltered') is not True:
        raise ValueError('unattested order')
    rows = doc.get('attempts')
    if not isinstance(rows, list) or len(rows) != last - first + 1:
        raise ValueError('missing or extra attempts')
    commands = {BASE + ' ' + mode}
    if mode == 'whole':
        commands.add(BASE)
    seen, history = set(), []
    for seq, row in enumerate(rows, first):
        if not isinstance(row, dict):
            raise ValueError(f'{seq}: missing receipt')
        run = row.get('run_id')
        if (type(row.get('seq')) is not int or row['seq'] != seq or not isinstance(run, str)
                or not run.strip() or run != run.strip() or run in seen):
            raise ValueError(f'{seq}: invalid order or repeated run')
        seen.add(run)
        if (row.get('source') != source or row.get('build') != build or row.get('host') != host
                or row.get('command') not in commands):
            raise ValueError(f'{seq}: target mismatch')
        output = row.get('output')
        if (type(row.get('rc')) is not int or row.get('complete_log') is not True
                or not isinstance(output, str) or not output.strip()):
            raise ValueError(f'{seq}: incomplete receipt')
        ok = row['rc'] == 0 and passed(output, mode)
        history.append(dict(seq=seq, run_id=run, rc=row['rc'], eligible=ok))
    return dict(mode=mode, history=history, eligible=all(r['eligible'] for r in history[-3:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger', type=Path)
    for key in ('sha256', 'mode', 'source', 'build', 'host', 'first', 'last'):
        parser.add_argument('--' + key, required=True, type=int if key in ('first', 'last') else str)
    args = vars(parser.parse_args())
    try:
        result = check(args.pop('ledger').read_bytes(), **args)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))
    return 0 if result['eligible'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
