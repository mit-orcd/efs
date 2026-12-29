"""D173. Read a retained automatic-formation sample, or stop four new ones.

The observer reads complete CRC-checked records only. No clock is stored in
those records. Times are bounds, not measured instants of proposal or sync.
No mount, no explicit mkfs, no changes to a prior run. No process is started
in analyze mode. Live runs need three local ports per case and a new directory
inside EFS_STORE_ROOT. Run each stage on its own fresh three-member cluster.
"""
import argparse
from contextlib import redirect_stdout
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import sys
import time
import zlib

sys.dont_write_bytecode = True
import d173_formation_sample as sampler  # noqa: E402

STAGES = ('proposed', 'committed', 'applied', 'stored')
NODES = (1, 2, 3)
G2 = re.compile(r'group 2 hosted=1 role=(\w+) .*?term=(\d+) commit=(\d+) applied=(\d+) .*? last=(\d+) ')
STAMP = r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z)'


def frames(stream, order, live=False):
    """raft_log.c rec_encode (BE) and kv_wal.c replay_file (LE), including zero preallocation."""
    while True:
        hdr = stream.read(8)
        if not hdr or hdr == bytes(8):
            return
        if len(hdr) == 8:
            crc, length = struct.unpack(order + 'II', hdr)
            if 0 < length <= 16 * 1024 * 1024:
                data = stream.read(length)
                if len(data) == length and zlib.crc32(data) == crc:
                    yield data
                    continue
        if live:  # A concurrent append can be partial. Never infer an event from it.
            return
        raise ValueError(f'bad frame at or before offset {stream.tell()}')


def raft_entries(md, live=False):
    """Surviving group 2 entries of a fresh, unrotated log. An empty command is a no-op."""
    entries = {}
    with (md / 'log/raft.log').open('rb') as stream:
        if stream.read(8) != b'RFL1\0\0\0\1':
            if live:
                return {}
            raise ValueError('unknown Raft header')
        for data in frames(stream, '>', live):
            kind, group = struct.unpack_from('>BI', data)
            if group != 2:
                continue
            if kind == 2:
                index, term, size = struct.unpack_from('>QQI', data, 5)
                if len(data) != size + 25 or index in entries:
                    raise ValueError('bad group 2 entry')
                entries[index] = (term, data[25:])
            elif kind == 3:
                start, = struct.unpack_from('>Q', data, 5)
                entries = {i: e for i, e in entries.items() if i < start}
            elif kind not in (1, 5):
                raise ValueError('not an unrotated formation log')
    return entries


def salt_entries(entries):
    # EFS_MD_CMD_SALT, anchor 2, salt, encoded membership.
    return {idx: cmd[13:] for idx, (_, cmd) in entries.items()
            if len(cmd) > 13 and cmd.startswith(b'\x1a\0\0\0\2')}


def wal_membership(md, live=False):
    """Find an anchor PUT with its apply cursor in the same atomic KV batch."""
    wals = [p for p in (md / 'kv').glob('wal.*') if p.suffix[1:].isdigit()]
    for path in sorted(wals, key=lambda p: int(p.suffix[1:])):
        with path.open('rb') as stream:
            hdr = stream.read(20)
            if not hdr or hdr == bytes(20):  # reservation of the next log
                continue
            if (len(hdr) != 20 or hdr[:8] != b'EFSKVW01' or
                    zlib.crc32(hdr[:16]) != struct.unpack_from('<I', hdr, 16)[0]):
                if live:
                    continue
                raise ValueError(f'bad KV header {path}')
            for data in frames(stream, '<', live):
                n, = struct.unpack_from('<I', data)
                off, membership, cursor = 4, None, None
                for _ in range(n):
                    op, kl, vl = struct.unpack_from('<BII', data, off)
                    off += 9
                    key, value = data[off:off+kl], data[off+kl:off+kl+vl]
                    off += kl + vl
                    if op == 1 and key == b'\x00\x02\x37':
                        membership = value
                    if op == 1 and key == b'\xff\xffraft\2':
                        cursor, check = struct.unpack('>QQ', value)
                        if cursor ^ check != (1 << 64) - 1:
                            raise ValueError('invalid atomic group 2 cursor')
                if off != len(data):
                    raise ValueError('bad KV batch length')
                if membership is not None:
                    return cursor, membership
    return None, None


def probes(path, node):
    """Yield RPC time brackets with role, term, commit, applied and tail on one member."""
    stamp = None
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        m = re.match(r'^(\d+) (\d+) ([123]) 127\.0\.0\.1:\d+ (\d+)$', line)
        if m:
            start, end, order, rc = map(int, m.groups())
            stamp = (start, end) if node == order and rc == 0 else None
        row = G2.search(line)
        if stamp and row:
            yield (*stamp, row[1], *map(int, row.groups()[1:]))


def ms(ns):
    """Format relative to the trial start, in ms, rounding up to a microsecond."""
    return f'{(ns + 999) // 1000 / 1000:.3f}'


def trace(work):
    logs = [(work / f'n{i}.log').read_text(errors='replace') for i in NODES]
    start = min(int(re.search(r'^(\d+) starting ', t, re.M)[1]) for t in logs)
    masks = list(map(int, (work / 'read.log').read_text().rstrip().splitlines()[-1].split()))
    if len(masks) != 3:
        raise ValueError('no complete stopped reader result')
    print('Trial', work, 'upper bounds in ms from', start, 'Unix ns. No restart inferred.')
    print('member\tg2 index:opcode\tSALT indexes\tappend by\tcommit by\tapply by\tKV by\tstopped mask')
    for i, log in enumerate(logs, 1):
        md = work / f'n{i}/mdraft'
        entries = raft_entries(md)
        salts = salt_entries(entries)
        idx, value = wal_membership(md)
        kinds = ','.join(f'{n}:{cmd[0] if cmd else "noop"}' for n, (_, cmd) in entries.items())
        if value is not None and (idx not in salts or value != salts[idx]):
            raise ValueError(f'n{i} stored membership has no matching SALT and cursor')
        if bool(masks[i-1] & 2) != (value is not None):
            raise ValueError(f'n{i} stopped reader and first KV WAL membership disagree')
        limits = {}
        if salts:
            target = idx if idx is not None else min(salts)
            term = entries[target][0]
            # Each successful status observation gives an upper bound on its
            # recorded progress. A higher-term sample cannot identify this entry.
            for _, end, _, t, commit, applied, last in probes(work / 'views.log', i):
                if t == term:
                    for label, pos in [('append', last), ('commit', commit), ('apply', applied)]:
                        if pos >= target:
                            limits.setdefault(label, end)
            # The debug line is emitted INSIDE the apply scope. It bounds
            # commitment but precedes the atomic KV write and publication.
            match = re.search(STAMP + rf' raft-host: applied salt index={target} anchor=2\b', log)
            if match:
                moment = datetime.fromisoformat(match[1].replace('Z', '+00:00'))
                upper = int(moment.timestamp() * 1000 + .5) * 1000000 + 1000000
                for label in ('append', 'commit'):
                    limits[label] = min(upper, limits.get(label, upper))
            if value is not None and 'apply' in limits:
                limits['kv'] = limits['apply']
        print(i, kinds or '-', ','.join(map(str, salts)) or 'absent',
              *(ms(limits[k]-start) if k in limits else '?' for k in ('append','commit','apply','kv')),
              masks[i-1], sep='\t')
        for line in log.splitlines():
            if re.search(r'group=2 became leader|applied salt index=|automatic formation: rc=', line):
                print('  n' + str(i), line)


def inspect(reader, work, output):
    stores = [work / f'n{i}/mdraft/kv' for i in NODES]
    with (output / 'read.log').open('x') as log:
        result = subprocess.run([reader, *stores], stdout=subprocess.PIPE, stderr=log,
                                text=True, check=True, timeout=90)
        print(result.stdout.strip(), file=log)
    if not re.fullmatch(r'[0123] [0123] [0123]\s*', result.stdout):
        raise ValueError(result.stdout)
    return result.stdout.strip()


def observe(stage, work, endpoints, mgmt):
    """Stop on positive observations, never on a predicted delay."""
    matched = []
    for i, endpoint in enumerate(endpoints, 1):
        md = work / f'n{i}/mdraft'
        if not (md / 'log/raft.log').is_file():
            continue
        entries = raft_entries(md, live=True)
        salts = salt_entries(entries)
        if not salts:
            continue
        idx = min(salts)
        if stage == 'proposed':
            return f'local Raft append n{i} SALT={idx} (commit unknown)'
        if stage == 'stored':
            index, record = wal_membership(md, live=True)
            if record is not None and salts.get(index) == record:
                matched.append(f'n{i}={index}')
            continue
        before = time.time_ns()
        p = subprocess.run([mgmt, 'raft-status', endpoint], capture_output=True, text=True, timeout=10)
        with (work / 'views.log').open('a') as log:
            print(before, time.time_ns(), i, endpoint, p.returncode, file=log)
            print(p.stdout, p.stderr, file=log)
        row = G2.search(p.stdout)
        if p.returncode or not row or int(row[2]) != entries[idx][0]:
            continue
        commit, applied = int(row[3]), int(row[4])
        if (stage == 'committed' and row[1] == 'LEADER' and commit >= idx or
                stage == 'applied' and applied >= idx):
            return f'n{i} {row[1]} SALT={idx} commit={commit} applied={applied}'
    if len(matched) == 3:
        return 'KV WAL matches SALT+cursor on ' + ' '.join(matched) + ' (fsync time unknown)'


def start(args, work, endpoints, procs, restart=False):
    server = args.server_tree / args.binary
    env = dict(os.environ, TMPDIR=str(work), EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    options = ['--discovery-port', '0']
    if args.metadata:
        options.append('--metadata-only')
    if not restart and args.hold_commit and work.name == 'committed':
        arm = work / 'hold-g2'
        arm.write_text('2\n')
        env['EFS_FAULT_GROUP_APPLY_FILE'] = str(arm)
    output = work / 'restart' if restart else work
    for i, endpoint in enumerate(endpoints, 1):
        root = work / f'n{i}'
        if not restart:
            root.mkdir()
        with (output / f'n{i}.log').open('x') as log:
            if i == 1 and not restart:
                subprocess.run([server, '--init-cluster', endpoint, root, *options], env=env,
                               stdout=log, stderr=subprocess.STDOUT, timeout=60, check=True)
            argv = [endpoint] if i == 1 or restart else ['--join', endpoints[0], '--listen', endpoint]
            print(time.time_ns(), 'starting', endpoint, file=log, flush=True)
            procs[i] = subprocess.Popen([server, *argv, root, *options], env=env,
                                        stdout=log, stderr=subprocess.STDOUT)
        if not restart and i < 3:
            port = int(endpoint.split(':')[1])
            sampler.wait_for(list(procs.values()), endpoint, lambda: sampler.listening(port))


def finish(procs, work, output, metadata):
    refused = []
    for p in procs.values():
        if p.poll() is None:
            p.terminate()
    results = {i: p.wait(timeout=90) for i, p in procs.items()}
    for i, p in procs.items():
        log = (output / f'n{i}.log').read_text(errors='replace')
        if output != work and results[i] == 1 and 'missing membership' in log and 'listening on' not in log:
            reason = next(line for line in log.splitlines() if 'missing membership' in line)
            refused.append(f'n{i}: {reason}')
            continue
        root = work / f'n{i}'
        if metadata:
            root /= 'mdraft'
        record = (root / 'log/efsd.exit').read_text()
        (output / f'n{i}.exit').write_text(record)
        required = {f'pid={p.pid}', 'outcome=orderly', 'rc=0'}
        if metadata:
            required.add('metadata_persist=done')
        else:
            required.update(('put_sync=done', 'reclaim_journal=done', 'usage_flush=done'))
        if results[i] or not required.issubset(record.splitlines()):
            raise RuntimeError(f'failed orderly stop of n{i}, exit {results[i]}, {record}')
    return refused


def stage_test(args, stage, work, first_port):
    work.mkdir()
    endpoints = []
    for port in range(first_port, first_port + 3):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))
        endpoints.append(f'127.0.0.1:{port}')
    procs = {}
    observed = None
    mgmt = args.server_tree / 'efs-mgmt'
    try:
        start(args, work, endpoints, procs)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and all(p.poll() is None for p in procs.values()):
            observed = observe(stage, work, endpoints, mgmt)
            if observed:
                break
            time.sleep(.02)
    finally:
        stop_ns = time.time_ns()
        finish(procs, work, work, args.metadata)
    print(stage, 'stop requested at', stop_ns, 'ns from', observed, flush=True)
    before = inspect(args.reader, work, work)
    # Restart reuses the logs and stores. Preserve the pre-restart reading.
    with (work / 'before.txt').open('x') as output, redirect_stdout(output):
        trace(work)
    print((work / 'before.txt').read_text(), end='', flush=True)
    if not observed:
        return 'NOTRUN', 'trigger not observed', before, '-'
    after_dir = work / 'restart'
    after_dir.mkdir()
    procs = {}
    ready = False
    try:
        start(args, work, endpoints, procs, restart=True)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and all(p.poll() is None for p in procs.values()):
            if sampler.ready(mgmt, endpoints, after_dir):
                # Require the actual group 2 key before declaring a recovered
                # cluster. The read-only inspector checks both after stop.
                results = [subprocess.run([mgmt, 'kvdigest', ep, '2', '55'], capture_output=True,
                                          text=True, timeout=10) for ep in endpoints]
                if all(not p.returncode and 'key 000237 ' in p.stdout for p in results):
                    ready = True
                    break
            time.sleep(.25)
        if not ready:
            # Allow the other two preflights to finish and log a refusal.
            time.sleep(.5)
    finally:
        refused = finish(procs, work, after_dir, args.metadata)
    after = inspect(args.reader, work, after_dir)
    if refused:
        return 'REFUSED', ' / '.join(refused), before, after
    if ready and after == '3 3 3':
        return 'COMPLETE', observed, before, after
    return 'FAIL', 'did not complete after restart', before, after


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='command', required=True)
    offline = sub.add_parser('analyze')
    offline.add_argument('trial', type=Path, nargs='+')
    run = sub.add_parser('run')
    run.add_argument('--server-tree', type=Path, required=True)
    run.add_argument('--binary', choices=('efsd','efsd-meta','tests/faults/efsd','tests/faults/efsd-meta'),
                     required=True)
    run.add_argument('--reader', type=Path, required=True)
    run.add_argument('--base', default=24200, type=int)
    run.add_argument('--stage', choices=STAGES, action='append')
    run.add_argument('--hold-commit', action='store_true', help='hold group 2 apply only for the commit case')
    args = ap.parse_args()
    if args.command == 'analyze':
        for trial in args.trial:
            trace(trial)
        return
    if args.hold_commit and not args.binary.startswith('tests/faults/'):
        ap.error('--hold-commit requires a hook build')
    if os.geteuid() == 0 or socket.gethostname().split('.')[0] != 'fcstor012':
        ap.error('run only as the booked ordinary user on fcstor012')
    if any(k.startswith('EFS_FAULT_') for k in os.environ):
        ap.error('unset inherited test-hook settings before starting')
    args.server_tree = args.server_tree.resolve(strict=True)
    args.reader = args.reader.resolve(strict=True)
    args.metadata = args.binary.endswith('efsd-meta')
    sys.path.insert(0, str(args.server_tree / 'tests'))
    from store_root import store_root
    root = Path(store_root())
    stages = list(dict.fromkeys(args.stage or STAGES))
    if not re.fullmatch(r'/data1/\d\d/.+', str(root)):
        ap.error('EFS_STORE_ROOT must name a run inside the assigned numbered slot')
    low, high = map(int, os.environ.get('EFS_EVIDENCE_PORTS', '24200-24259').split('-'))
    if not max(24200, low) <= args.base <= min(24259, high) + 1 - 3 * len(stages):
        ap.error('expected three private ports per stage within 24200-24259')
    top = root / ('stages-' + args.binary.replace('/', '-'))
    top.mkdir()
    print('kept', top, flush=True)
    with (top / 'build.sha256').open('x') as log:
        for path in [args.server_tree / args.binary, args.server_tree / 'efs-mgmt', args.reader]:
            print(hashlib.sha256(path.read_bytes()).hexdigest(), path, file=log)

    def interrupted(signum, frame):
        raise InterruptedError(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    bad = False
    with (top / 'results.tsv').open('x') as out:
        print('stage\trestart\tdetail\tbefore\tafter', file=out)
        for k, stage in enumerate(stages):
            try:
                row = stage_test(args, stage, top / stage, args.base + k * 3)
            except (ValueError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
                if isinstance(exc, InterruptedError):
                    raise
                row = ('FAIL', str(exc).replace('\n', ' '), '-', '-')
            print(stage, *row, sep='\t', file=out, flush=True)
            print(stage, *row, sep='\t', flush=True)
            bad |= row[0] in ('FAIL', 'NOTRUN')
    if bad:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
