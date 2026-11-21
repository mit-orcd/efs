"""One-round instrumentation-ON lifecycle. No normal-product guard bypass."""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat

MODE = 'put-attribution'
VARIANT = 'put-phase-instrumentation-on'
MAP_NAME = 'put-phase.map'
READER = 'put-phase-read'
READER_COMMAND = ['cc', '-O2', '-std=gnu11', '-Isrc/client',
                  'scripts/soak/put_phase_read.c', '-o', 'put-phase-read']


def metadata():
    return dict(enabled=True, mode=MODE, host='efs1', service='client-b',
                environment={'EFS_PUT_PHASE_PATH': MAP_NAME},
                acceptance='attribution-only', rounds=1, coverage_mount='mount-b',
                boundaries=['before-round', 'after-round'], snapshot_cap=65536)


def validate_build(build):
    if (build.get('probe') is not None or build.get('fault_scope') != 'none; instrumentation-only'
            or build.get('build_variant') != VARIANT
            or build.get('build_command') != ['make', 'EFS_PUT_PHASE_DIAGNOSTICS=1']
            or build.get('compile_definitions') != {'EFS_PUT_PHASE_DIAGNOSTICS': 1}):
        raise ValueError('explicit PUT instrumentation-ON build required')
    reader = build.get('reader', {})
    if (reader.get('source') != build.get('source') or
            reader.get('command') != READER_COMMAND or
            not isinstance(reader.get('compiler'), str) or not 0 < len(reader['compiler']) <= 1024 or
            not re.fullmatch('[0-9a-f]{64}', reader.get('sha256', ''))):
        raise ValueError('exact native reader build provenance required')


def validate_manifest(m):
    if (not m.get('identity', '').startswith('mac-continuous-diagnostic-') or
            m.get('diagnostic') != metadata()):
        raise ValueError('invalid PUT attribution scope')
    build = m.get('instrumentation_build', {})
    validate_build(build)
    if build.get('source') != m['source'] or build.get('hashes') != m['binaries']:
        raise ValueError('instrumentation source/binary mismatch')
    if m.get('memory_max', {}).get('client') != '250M' or m.get('memory_max', {}).get('coverage') != '250M':
        raise ValueError('PUT attribution memory bounds changed')


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        if f.read(4) != b'\x7fELF':
            raise ValueError('expected Linux ELF')
        f.seek(0)
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def process_identity(root, manifest, pid, proc=Path('/proc')):
    """Pin PID start ticks, command, cgroup, environment and running ELF hash."""
    p = proc / str(pid)
    before = (p/'stat').read_text().rsplit(')', 1)[1].split()[19]
    expected = str(root/'bin/efs-fuse')
    if os.readlink(p/'exe') != expected:
        raise ValueError('running executable path mismatch')
    cmd = (p/'cmdline').read_bytes().split(b'\0')
    if cmd != [expected.encode(), b'192.168.2.11:19433', str(root/'mount-b').encode(), b'-f', b'']:
        raise ValueError('producer command mismatch')
    unit = manifest['units']['efs1']['client-b']
    if not any(line.split(':', 2)[-1] == '/system.slice/'+unit
               for line in (p/'cgroup').read_text().splitlines()):
        raise ValueError('producer cgroup mismatch')
    env = (p/'environ').read_bytes().split(b'\0')
    if env.count(b'EFS_PUT_PHASE_PATH='+str(root/MAP_NAME).encode()) != 1:
        raise ValueError('producer observer path mismatch')
    if any(e.startswith(b'EFS_') and (b'_PROF=' in e or b'_OBS=' in e) for e in env):
        raise ValueError('unexpected producer profiler environment')
    sha = digest(p/'exe')
    if sha != manifest['binaries']['efs-fuse']:
        raise ValueError('running ELF hash mismatch')
    after = (p/'stat').read_text().rsplit(')', 1)[1].split()[19]
    if before != after:
        raise ValueError('PID reused during verification')
    return dict(pid=pid, start_ticks=before, binary_sha256=sha,
                source=manifest['source'], build_variant=VARIANT, unit=unit)


class Collector:
    def __init__(self, root, manifest):
        validate_manifest(manifest)
        self.root, self.m = Path(root), manifest
        self.identity = None
        self.rows = []

    def boundary(self, label):
        from put_phase_snapshot import SIZE, encode, read_snapshot
        if label not in metadata()['boundaries'] or any(r['boundary'] == label for r in self.rows):
            raise ValueError('invalid or repeated boundary')
        row = dict(boundary=label, status='unavailable', scope='process-lifetime; not case-exclusive')
        self.rows.append(row)  # persist failures, never fabricate a zero snapshot
        try:
            if socket.gethostname().split('.')[0] != 'efs1':
                raise ValueError('collector must run on efs1')
            reader = self.root/'bin'/READER
            if reader.is_symlink() or digest(reader) != self.m['instrumentation_build']['reader']['sha256']:
                raise ValueError('reader ELF hash mismatch')
            fd = os.open(self.root/MAP_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_size != SIZE or stat.S_IMODE(st.st_mode) != 0o400 or st.st_uid != os.getuid():
                    raise ValueError('mapping ownership/type/size mismatch')
                # Header identity is immutable after exclusive publication.
                pid = int.from_bytes(os.pread(fd, 8, 6*8), byteorder=__import__('sys').byteorder)
                if not 0 < pid < 2**31:
                    raise ValueError('invalid producer PID')
                identity = process_identity(self.root, self.m, pid)
                snapshot = read_snapshot(fd, pid, reader)
                if identity != process_identity(self.root, self.m, pid):
                    raise ValueError('producer identity changed during snapshot')
                pin = dict(identity, map_device=st.st_dev, map_inode=st.st_ino,
                           producer_start_ns=snapshot['producer_start_ns'])
                if self.identity is not None and self.identity != pin:
                    raise ValueError('producer or mapping changed between boundaries')
                encode(snapshot)  # fixed 64KiB cap before retaining
                self.identity = pin
                row.update(status='captured', snapshot=snapshot, provenance=pin,
                           reader=self.m['instrumentation_build']['reader'])
            finally:
                os.close(fd)
        except Exception as exc:
            row['error'] = type(exc).__name__+': '+str(exc)[:256]
        return row['status'] == 'captured'

    def result(self):
        from put_phase_snapshot import encode
        result = dict(mode=MODE, acceptance='attribution-only', boundaries=self.rows,
                      interpretation='Two process-lifetime snapshots, including background activity; '
                      'not case-exclusive counts or latency; no subtraction or nested phase sum.')
        # Two snapshots + bounded provenance: hard total cap 64KiB as well.
        encode(result)
        return result
