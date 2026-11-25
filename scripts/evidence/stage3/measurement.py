#!/usr/bin/env python3
"""Bounded offline G/H/J fixture producer. Never starts a daemon or a workload."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
LIMIT = 1024 * 1024
MAX_EVENTS = 4096


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


phases = module('phases', 'scripts/evidence/measurement/stage3_round_phases.py')
windows = module('windows', 'scripts/evidence/p3j/p3j_windows.py')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def reduce_stream(raw):
    """Accept only a complete, ordered fixture stream, never partial accounting.

    Apply callbacks prove committed entries in this real-core fixture. Replica
    callbacks are deduplicated by group/index; conflicting terms/tags fail.
    Explicit queue boundaries alone define J windows (not WAL adjacency).
    """
    if len(raw) > LIMIT:
        raise ValueError('stream exceeds 1 MiB')
    rows = [json.loads(line) for line in raw.splitlines()]
    calls, proposed, refused, applied = {}, {}, set(), {}
    phase_lines, arrival_windows = [], []
    pending, end, count = None, False, 0
    window_id, seen_windows, apply_callbacks = None, set(), 0
    arrivals = set()
    for row in rows:
        if end:
            raise ValueError('trailing records')
        if row.get('control') != 'end':
            count += 1
            if type(row.get('seq')) is not int or row['seq'] != count or count > MAX_EVENTS:
                raise ValueError('event gap/reordering/overflow')
        if 'control' in row:
            control = row['control']
            if control == 'window_open' and pending is None:
                window_id = row['window']
                if window_id in seen_windows:
                    raise ValueError('duplicate window')
                seen_windows.add(window_id)
                pending = []
            elif control == 'window_close' and pending is not None:
                if row['window'] != window_id:
                    raise ValueError('window identity mismatch')
                arrival_windows.append(pending)
                pending = None
            elif control == 'end' and pending is None:
                if row['events'] != count or row['dropped'] != 0:
                    raise ValueError('loss or event-count mismatch')
                end = True
            else:
                raise ValueError('unbalanced window or unknown control')
            continue
        if 'phase' in row:
            phase_lines.append(row['phase'])
            continue
        kind, call = row['kind'], row['call']
        identity = (row['group'], row['index'])
        value = (row['term'], row['tag'], call)
        if kind == 'arrival':
            if pending is None or call in arrivals:
                raise ValueError('arrival outside observed window or duplicate')
            arrivals.add(call)
            # These opaque labels describe this fixture only.
            pending.append(dict(group=row['group'], session=row['session'], epoch=row['epoch'], seq=call))
        elif kind == 'call':
            if call in calls:
                raise ValueError('duplicate call')
            calls[call] = row['tag']
        elif kind == 'proposed':
            if call not in calls or call in proposed or calls[call] != row['tag']:
                raise ValueError('unmatched proposal')
            proposed[call] = (identity, value)
        elif kind == 'refused':
            if call not in calls or call in refused:
                raise ValueError('unmatched refusal')
            refused.add(call)
        elif kind == 'apply':
            apply_callbacks += 1
            if call not in calls or row['index'] <= 0 or row['term'] <= 0:
                raise ValueError('unmatched apply')
            if identity in applied and applied[identity] != value:
                raise ValueError('conflicting committed identity')
            applied[identity] = value
        else:
            raise ValueError('unknown event')
    if not end:
        raise ValueError('missing end marker: coverage unknown')
    if set(calls) != set(proposed) | refused or set(proposed) & refused:
        raise ValueError('missing or conflicting call outcome')
    for identity, value in applied.items():
        if proposed.get(value[2]) != (identity, value):
            raise ValueError('apply/proposal mismatch')
    if not arrivals <= set(proposed):
        raise ValueError('arrival not proposed')
    tags = {}
    for _, tag, _ in applied.values():
        tags[str(tag)] = tags.get(str(tag), 0) + 1
    j_input = dict(mib=1, windows=arrival_windows)
    return dict(verdict='PASS', meaning='fixture accounting only',
                calls=len(calls), accepted_proposals=len(proposed),
                refused_calls=len(refused), committed_entries=len(applied),
                replica_apply_callbacks=apply_callbacks,
                accepted_without_observed_commit=len(proposed)-len(applied),
                committed_entry_tags=tags, events=count, dropped=0,
                writer_blocked_rounds=None, per_file_histogram=None,
                phases=phases.summarize(phase_lines),
                p3j_input=j_input, p3j_model=windows.summarize(j_input),
                p3j_denominator='synthetic 1 MiB; not workload throughput')


def produce(evidence_dir=None):
    prefix = (ROOT / 'tests/test_raft.c').read_text().split('static void test_election_i1(void)', 1)
    if len(prefix) != 2:
        raise ValueError('Raft fixture boundary changed')
    code = prefix[0] + (ROOT / 'scripts/evidence/stage3/probe.c').read_text()
    dependencies = ['src/raft/raft.c', 'src/raft/raft_mem.c', 'src/common/batch_obs.c',
                    'scripts/evidence/stage3/telemetry_stub.c']
    tracked = dependencies + ['tests/test_raft.c', 'scripts/evidence/stage3/probe.c',
                             'scripts/evidence/stage3/measurement.py',
                             'scripts/evidence/measurement/stage3_round_phases.py',
                             'scripts/evidence/p3j/p3j_windows.py', 'src/server/write_prof.h']
    tracked += [str(p.relative_to(ROOT)) for p in sorted((ROOT/'include/efs').glob('*.h'))]
    hashes = {p: digest((ROOT/p).read_bytes()) for p in tracked}
    with tempfile.TemporaryDirectory(prefix='efs-stage3-measurement-') as directory:
        source, binary = Path(directory)/'probe.c', Path(directory)/'probe'
        source.write_text(code)
        command = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE',
                   '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread',
                   '-I'+str(ROOT/'include'), '-I'+str(ROOT/'src/server')]
        command += shlex.split(os.environ.get('EFS_TEST_CFLAGS', '-O1 -g'))
        command += [str(source)] + [str(ROOT/p) for p in dependencies] + ['-o', str(binary)]
        subprocess.run(command, check=True, timeout=60, capture_output=True)
        result = subprocess.run([str(binary)], check=True, timeout=15, capture_output=True)
        # Retain exact producer evidence even if validation below refuses it.
        if evidence_dir is not None:
            (evidence_dir/'events.jsonl').write_bytes(result.stdout)
            (evidence_dir/'stderr.txt').write_bytes(result.stderr)
        if any(digest((ROOT/p).read_bytes()) != h for p, h in hashes.items()):
            raise ValueError('sources changed during run')
        # a gate tree is a `git archive` with no .git: record that instead of failing the run
        git = [subprocess.run(['git', *a], cwd=ROOT, capture_output=True, text=True) for a in (('rev-parse', 'HEAD'), ('status', '--porcelain'))]
        metadata = dict(source_commit=git[0].stdout.strip() if git[0].returncode == 0 else 'not a git checkout',
                        source_dirty=bool(git[1].stdout) if git[1].returncode == 0 else None,
                        source_sha256=hashes, generated_source_sha256=digest(code.encode()),
                        binary_sha256=digest(binary.read_bytes()), build_argv=command,
                        compiler=subprocess.check_output(shlex.split(os.environ.get('CC', 'cc'))+['--version'], text=True).splitlines()[0],
                        environment=platform.platform(), tag='stage3-local-fixture', members=3, run=1,
                        transport='in-process', mounts=0, np=1, quota=None,
                        efs_env={k: os.environ[k] for k in ('EFS_TEST_CFLAGS', 'EFS_TEST_EARLY_READ_ACK') if k in os.environ},
                        p1_reference=None, performance_comparable=False,
                        io='memory only', timing='virtual G samples; no performance measurement',
                        fixture='5 proposal calls, 2 explicit arrivals; bounded three-peer Raft core',
                        live_gates={name:'NOTRUN' for name in ('P1', 'private_AB', 'affected_Stage2', 'P3-G', 'P3-H', 'P3-J', 'P4')})
    return dict(metadata=metadata, raw_sha256=digest(result.stdout),
                raw=result.stdout.decode(), stderr=result.stderr.decode(), summary=reduce_stream(result.stdout))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True, help='new evidence directory (outside Git or ignored artifacts)')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    try:
        result = produce(args.out)
        (args.out/'events.jsonl').write_text(result.pop('raw'))
        (args.out/'stderr.txt').write_text(result.pop('stderr'))
        (args.out/'result.json').write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
        (args.out/'p3j-input.json').write_text(json.dumps(result['summary']['p3j_input'])+'\n')
        print(json.dumps(result['summary'], sort_keys=True))
    except Exception as error:
        if getattr(error, 'stdout', None):
            (args.out/'failure-stdout.txt').write_bytes(error.stdout)
        (args.out/'failure.txt').write_text('FAIL: '+repr(error)+'\n'+
            (getattr(error, 'stderr', b'') or b'').decode(errors='replace'))
        raise


if __name__ == '__main__':
    main()
