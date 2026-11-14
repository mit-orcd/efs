#!/usr/bin/env python3
"""Fresh, retained end-to-end metrics comparison on a dedicated Linux/FUSE VM.

Each arm uses identical normal binaries, fresh three-member TCP/O_DIRECT stores,
two FUSE mounts, four application threads, and active one-second reporters.
EFS_IO_STATS=counters is held constant to isolate the four phase-metrics modes.
No cache dropping or process interference. --compact retains verified result
receipts and prunes only closed arms, bounding storage across the campaign.
"""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k

MODES = ('off', 'counters', 'sampled', 'full')
# Balanced Williams design: each mode occupies each position once, each ordered
# adjacent pair occurs once. Eight blocks repeat the complete design twice.
ORDERS = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))


def save(path, value):
    with path.open('x') as f:
        json.dump(value, f, indent=2)


def foreign(allowed=()):
    found = []
    for p in Path('/proc').iterdir():
        if p.name.isdigit() and int(p.name) not in allowed:
            try:
                name = (p / 'comm').read_text().strip()
                if name in ('efsd', 'efs-fuse'):
                    found.append((int(p.name), name))
            except OSError:
                pass
    return found


def cpu(pids):
    ticks = 0
    for pid in pids:
        # comm can contain spaces: split after its last closing parenthesis.
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        ticks += int(fields[11]) + int(fields[12])
    r = resource.getrusage(resource.RUSAGE_SELF)
    return ticks / os.sysconf('SC_CLK_TCK') + r.ru_utime + r.ru_stime


def parallel(fn):
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(fn, range(4)))


def arm(output, mode, profile, read_passes, perf=None, leader=1, write_passes=32):
    output.mkdir()
    assert not foreign(), 'other EFS workload present; leave it untouched'
    assert k.fuse_ok(), 'FUSE unavailable'
    k.EFSD = ROOT / 'efsd'
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_')}
    env.update(EFS_TRANSPORT='tcp', EFS_METRICS=mode, EFS_IO_STATS='counters')
    c = k.Cluster(output, 'cluster', [1, 2, 3], env)
    mounts, owned = [], []
    result = dict(state='FAIL', mode=mode, profile=profile, profiled=perf is not None, leader=leader, phases={}, topology={})
    samples = {}
    def settings(name):
        return dict(env, EFS_METRICS_PATH=str(output / (name + '.json')))
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env=settings('n' + str(i)), quota='2G')
            owned.append(c.procs[i])
        c.wait_members((1, 2, 3), 3)
        c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))
        k.place_leaders(c, leader)
        writer = k.Mount(c, 1, 'write', env=settings('writer')); mounts.append(writer)
        reader = k.Mount(c, 2, 'read', env=settings('reader')); mounts.append(reader)
        pids = [p.pid for p in owned] + [m.p.pid for m in mounts]
        payload = bytes(range(256)) * 16
        block = bytes(range(256)) * 4096
        # Identical untimed warm-up, independent client verification.
        for i in range(64):
            with (writer.path / f'warm-{i}').open('xb', buffering=0) as f:
                assert f.write(payload) == len(payload)
                os.fsync(f.fileno())
            assert (reader.path / f'warm-{i}').read_bytes() == payload
        time.sleep(2)
        def topology():
            placement = {i: c.leader_placement(i) for i in (1, 2, 3)}
            assert all(v == {0: c.node_id(leader), 2: c.node_id(leader)} for v in placement.values()), placement
            events = {i: c.log(i).count('became leader') for i in (1, 2, 3)}
            return dict(placement=placement, events=events)
        def phase(name, fn, units):
            before_topology = topology()
            assert not foreign(pids), 'overlapping EFS workload'
            profiler = None
            if perf:
                # Explicit diagnostic-only arm, never accepted by comparison
                # reports. Profile only these owned processes, not the system.
                profile_log = (output / 'perf.log').open('x')
                profiler = subprocess.Popen(['sudo', '-n', 'env',
                    'LD_LIBRARY_PATH=' + str(perf.parent.parent / 'lib64'),
                    str(perf), 'record', '-e', 'cpu-clock', '-F', '99',
                    '--call-graph', 'dwarf,4096', '-p', ','.join(map(str, pids + [os.getpid()])),
                    '-o', str(output / 'perf.data'), '--', 'sleep', '90'],
                    stdout=profile_log, stderr=subprocess.STDOUT)
                time.sleep(1)
                assert profiler.poll() is None, 'profiler failed to attach'
            before_cpu = cpu(pids); start = time.perf_counter()
            values = parallel(fn)
            elapsed = time.perf_counter() - start
            used_cpu = cpu(pids) - before_cpu
            c.check_alive()
            after_topology = topology()
            assert before_topology == after_topology, 'leader changed during timed phase'
            result['topology'][name] = dict(before=before_topology, after=after_topology)
            assert not foreign(pids), 'overlapping EFS workload'
            latencies = sorted(x for v in values for x in v)
            samples[name] = latencies
            result['phases'][name] = dict(seconds=elapsed, cpu_seconds=used_cpu,
                units=units, units_per_second=units / elapsed,
                p95_ms=latencies[math.ceil(len(latencies) * .95) - 1] * 1000,
                max_ms=latencies[-1] * 1000)
            if profiler:
                assert profiler.wait(timeout=120) == 0, 'profiler failed'
                profile_log.close()
        def small(t):
            values = []
            for i in range(256):
                start = time.perf_counter()
                name = f'small-{t}-{i}'
                with (writer.path / name).open('xb', buffering=0) as f:
                    assert f.write(payload) == len(payload)
                    os.fsync(f.fileno())
                assert (reader.path / name).read_bytes() == payload
                values.append(time.perf_counter() - start)
            return values
        if profile not in ('read', 'write'):
            phase('durable_4k_roundtrip', small, 1024)
        def write_stream(t):
            values = []
            with (writer.path / f'stream-{t}').open('xb', buffering=0) as f:
                for _ in range(64 if profile == 'mixed' else 16):
                    start = time.perf_counter()
                    assert f.write(block) == len(block)
                    values.append(time.perf_counter() - start)
                start = time.perf_counter(); os.fsync(f.fileno())
                values.append(time.perf_counter() - start)
            return values
        if profile not in ('read', 'write'):
            phase('stream_write_fsync', write_stream, (256 if profile == 'mixed' else 64) * 1024 * 1024)
        else:
            parallel(write_stream)
        def read_stream(t, repetitions=1):
            values = []
            for _ in range(repetitions):
                with (reader.path / f'stream-{t}').open('rb', buffering=0) as f:
                    for _ in range(64 if profile == 'mixed' else 16):
                        start = time.perf_counter()
                        assert f.read(len(block)) == block
                        values.append(time.perf_counter() - start)
                    assert f.read(1) == b''
            return values
        if profile == 'write':
            # Precomputed distinct pass patterns; allocation is outside timing.
            patterns = [bytes([i % 251]) * len(block) for i in range(write_passes)]
            def overwrite(t):
                values = []
                with (writer.path / f'stream-{t}').open('r+b', buffering=0) as f:
                    for pattern in patterns:
                        f.seek(0)
                        for _ in range(16):
                            start = time.perf_counter()
                            assert f.write(pattern) == len(pattern)
                            values.append(time.perf_counter() - start)
                        start = time.perf_counter(); os.fsync(f.fileno())
                        values.append(time.perf_counter() - start)
                return values
            phase('sustained_write_fsync', overwrite, 64 * write_passes * 1024 * 1024)
            # Independent-client final exact verification, outside write timing.
            block = patterns[-1]
            parallel(read_stream)
            result.update(write_passes=write_passes, written_bytes=64 * write_passes * 1024 * 1024, fsyncs=4 * write_passes)
        elif profile == 'mixed':
            phase('stream_read_verify', read_stream, 256 * 1024 * 1024)
        else:
            # EFS sets direct_io=1/keep_cache=0 on normal FUSE opens: repeated
            # application reads still traverse FUSE; server caches remain warm.
            parallel(read_stream)
            time.sleep(2)
            phase('sustained_read_verify', lambda t: read_stream(t, read_passes), 64 * read_passes * 1024 * 1024)
        time.sleep(2)
        if mode != 'off':
            telemetry = []
            for name in ('writer', 'reader', 'n1', 'n2', 'n3'):
                for attempt in range(100):
                    try:
                        d = json.loads((output / (name + '.json')).read_text())
                        break
                    except ValueError:
                        time.sleep(.01)
                else:
                    raise AssertionError('unreadable reporter')
                assert d['unavailable_threads'] == 0, 'incomplete metrics coverage'
                assert d['mode'] == MODES.index(mode)
                assert all(s['samples'] == 0 for s in d['stages']) if mode == 'counters' else any(s['samples'] for s in d['stages'])
                telemetry.append(dict(process=name, calls=sum(s['calls'] for s in d['stages']),
                                      samples=sum(s['samples'] for s in d['stages']), unavailable_threads=d['unavailable_threads']))
            result['telemetry'] = telemetry
        else:
            assert not list(output.glob('*.json'))
        result.update(state='PASS', verified_bytes=(64 if profile == 'write' else 260 if profile == 'mixed' else 64 * read_passes + (4 if profile == 'combined' else 0)) * 1024 * 1024,
                      loadavg=os.getloadavg(), io_stats='counters')
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
        result.update(daemon_exitcodes=[p.poll() for p in owned],
                      mount_exitcodes=[m.p.poll() for m in mounts],
                      mounts_remaining=sum(m.mounted() for m in mounts))
        if any(x != 0 for x in result['daemon_exitcodes'] + result['mount_exitcodes']) or result['mounts_remaining']:
            result['state'] = 'FAIL_CLEANUP'
        save(output / 'samples.json', samples)
        save(output / 'result.json', result)
    assert result['state'] == 'PASS', result


def prune_arm(dest):
    """Delete only a closed private arm's raw files; retain its result identity."""
    assert dest.is_dir() and not dest.is_symlink()
    assert not (dest / 'pruned.json').exists(), 'arm already pruned'
    raw = (dest / 'result.json').read_bytes()
    r = json.loads(raw)
    assert r['daemon_exitcodes'] == [0, 0, 0]
    assert r['mount_exitcodes'] == [0, 0] and r['mounts_remaining'] == 0
    assert not foreign(), 'refuse pruning with EFS processes active'
    assert not any(p == dest or dest in p.parents for p in
                   (Path(line.split()[1]).resolve() for line in Path('/proc/mounts').read_text().splitlines()))
    removed = []
    for p in dest.iterdir():
        if p.name == 'result.json': continue
        assert not p.is_symlink(), 'unexpected symlink in private arm'
        removed.append(p.name)
        if p.is_dir(): shutil.rmtree(p)
        else: p.unlink()
    save(dest / 'pruned.json', dict(state='COMPLETE', result_sha256=hashlib.sha256(raw).hexdigest(), removed=sorted(removed)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--mode', choices=MODES)
    p.add_argument('--blocks', type=int, default=8)
    p.add_argument('--profile', choices=('mixed', 'read', 'combined', 'write'), default='mixed')
    p.add_argument('--read-passes', type=int, default=64)
    p.add_argument('--write-passes', type=int, default=32)
    p.add_argument('--leader', type=int, choices=(1, 2, 3), default=1)
    p.add_argument('--compact', action='store_true', help='retain compact receipts and prune closed raw fixtures after each arm')
    p.add_argument('--perf', type=Path, help='diagnostic only: private perf executable; sudo required')
    a = p.parse_args(); a.output = a.output.resolve()
    assert 1 <= a.read_passes <= 4096
    assert 1 <= a.write_passes <= 128
    assert not a.perf or (a.mode and a.profile == 'read'), 'profiling is separate from comparisons'
    if a.mode:
        if a.compact: assert shutil.disk_usage(a.output.parent).free >= 8 * 1024**3, 'insufficient guest headroom'
        try:
            arm(a.output, a.mode, a.profile, a.read_passes, a.perf, a.leader, a.write_passes)
        finally:
            if a.compact and (a.output / 'result.json').exists(): prune_arm(a.output)
        return
    assert a.blocks > 0 and a.blocks % 4 == 0
    a.output.mkdir()
    save(a.output / 'manifest.json', dict(blocks=a.blocks, order=ORDERS, profile=a.profile, read_passes=a.read_passes, write_passes=a.write_passes, leader=a.leader,
        compact=a.compact, platform=platform.platform(), cpus=os.cpu_count(), source_commit=subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip() if (ROOT / '.git').exists() else 'see archive receipt',
        binaries={name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ('efsd', 'efs-fuse', 'efs-mgmt')},
        materiality='Investigate >5% median paired elapsed-time or CPU increase; retain all arms and uncertainty, no sample exclusion.',
        io_stats='counters', reporter='enabled in counters/sampled/full', threads=4))
    for b in range(a.blocks):
        for pos, m in enumerate(ORDERS[b % 4]):
            mode = MODES[m]; dest = a.output / f'block-{b:02d}-{pos}-{mode}'
            assert not foreign(), 'foreign workload: stop without interference'
            if a.compact: assert shutil.disk_usage(a.output).free >= 8 * 1024**3, 'insufficient guest headroom'
            with (a.output / (dest.name + '.log')).open('x') as log:
                rc = subprocess.call([sys.executable, __file__, '--output', str(dest), '--mode', mode, '--profile', a.profile, '--read-passes', str(a.read_passes), '--leader', str(a.leader), '--write-passes', str(a.write_passes)],
                                     stdout=log, stderr=subprocess.STDOUT, timeout=600)
            print(json.dumps(dict(block=b, mode=mode, rc=rc)), flush=True)
            if a.compact:
                if (dest / 'result.json').exists(): prune_arm(dest)
                log_path = a.output / (dest.name + '.log')
                if rc:
                    with log_path.open('rb') as f:
                        f.seek(max(0, log_path.stat().st_size - 4096)); tail = f.read().decode(errors='replace')
                    save(a.output / (dest.name + '.failure.json'), dict(rc=rc, diagnostic_tail=tail))
                log_path.unlink()
            if rc:
                raise SystemExit(rc)
    save(a.output / 'complete.json', dict(state='PASS', arms=a.blocks * 4))


if __name__ == '__main__':
    main()
