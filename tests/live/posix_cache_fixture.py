#!/usr/bin/env python3
"""Exact-byte nonfaulting pressure fixture for the low-cache POSIX gate."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import errno
import hashlib
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'posix'))
from posix_identity import A, B, C, actor, denied, ok

CHUNK = 128 * 1024
DATA_FILES = 4
CHUNKS_PER_FILE = 320
META_DIRS = 2000
PATCH = b'partial overwrite after a cold remount'
PATCH_OFFSET = CHUNK - 7
TRUNCATED = 2 * CHUNK - 19
TIMES = (946684800_000000000, 946684801_000000000)
FIXTURE = 'low-cache-fixture'


def block(file_index, chunk):
    return hashlib.shake_256(f'{file_index}:{chunk}'.encode()).digest(CHUNK)


def metadata_payload(index):
    return f'low cache metadata {index}\n'.encode() * 20


def write_all(stream, data):
    view = memoryview(data)
    while view:
        written = stream.write(view)
        if not written:
            raise OSError('write made no progress')
        view = view[written:]


def fill_data(base, index):
    with (base / f'data-{index}').open('xb', buffering=0) as stream:
        for part in range(CHUNKS_PER_FILE):
            write_all(stream, block(index, part))
        if index % 2 == 0:
            os.fsync(stream.fileno())


def setup(primary, peer):
    base = primary / FIXTURE
    base.mkdir()
    (base / 'metadata').mkdir()
    original = block(9, 0) + block(9, 1)
    with (base / 'rewrite').open('xb') as stream:
        stream.write(original)
        stream.flush()
        os.fsync(stream.fileno())
    assert (peer / FIXTURE / 'rewrite').read_bytes() == original
    for index in range(META_DIRS):
        directory = base / 'metadata' / f'{index:05d}'
        directory.mkdir()
        (directory / 'old').write_bytes(metadata_payload(index))
        (directory / 'old').rename(directory / 'file')
    with ThreadPoolExecutor(max_workers=DATA_FILES) as pool:
        list(pool.map(lambda index: fill_data(base, index), range(DATA_FILES)))


def expected_rewrite():
    expected = bytearray(block(9, 0) + block(9, 1))
    expected[PATCH_OFFSET:PATCH_OFFSET + len(PATCH)] = PATCH
    return expected[:TRUNCATED]


def mutate(primary, peer):
    base = primary / FIXTURE
    other = peer / FIXTURE
    assert (other / 'rewrite').read_bytes() == block(9, 0) + block(9, 1)
    with (base / 'rewrite').open('r+b', buffering=0) as stream:
        stream.seek(PATCH_OFFSET)
        write_all(stream, PATCH)
        stream.truncate(TRUNCATED)
        os.fsync(stream.fileno())
    assert (other / 'rewrite').read_bytes() == expected_rewrite()
    path = base / 'rewrite'
    os.chown(path, A, C)
    ok(actor(A, 'chmod', path, '0640'))
    denied(actor(B, 'utime', path, *TIMES), errno.EPERM)
    ok(actor(A, 'utime', path, *TIMES))
    witness = base / 'timestamp-witness'
    witness.write_bytes(b'timestamp witness')
    os.chown(witness, A, C)
    ok(actor(A, 'utime', witness, *TIMES))
    (base / 'rewrite').rename(base / 'renamed')
    (base / 'rewrite').write_bytes(b'new independent name')
    (base / 'rewrite').unlink()
    (base / 'rewrite').write_bytes(b'recreated')
    verify_mutated(other)


def verify_mutated(base):
    info = (base / 'renamed').stat()
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (A, C, 0o640)
    assert (info.st_size, info.st_mtime_ns) == (TRUNCATED, TIMES[1])
    # Keep the timestamp witness unread. Byte checks may legitimately update atime.
    witness = (base / 'timestamp-witness').stat()
    assert (witness.st_atime_ns, witness.st_mtime_ns) == TIMES
    assert (base / 'renamed').read_bytes() == expected_rewrite()
    assert (base / 'rewrite').read_bytes() == b'recreated'


def verify(primary, _peer):
    base = primary / FIXTURE
    verify_mutated(base)
    metadata = base / 'metadata'
    assert sorted(os.listdir(metadata)) == [f'{index:05d}' for index in range(META_DIRS)]
    for index in range(META_DIRS):
        directory = metadata / f'{index:05d}'
        assert os.listdir(directory) == ['file'], directory
        assert (directory / 'file').read_bytes() == metadata_payload(index), directory
    for index in range(DATA_FILES):
        with (base / f'data-{index}').open('rb') as stream:
            for part in range(CHUNKS_PER_FILE):
                assert stream.read(CHUNK) == block(index, part), (index, part)
            assert stream.read(1) == b'', index


def main():
    steps = {'setup': setup, 'mutate': mutate, 'verify': verify}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step', choices=steps)
    parser.add_argument('primary', type=Path)
    parser.add_argument('peer', type=Path)
    args = parser.parse_args()
    os.environ['EFS_POSIX_ACTOR_TRACE'] = '1'
    steps[args.step](args.primary, args.peer)
    print(f'{args.step}: PASS', flush=True)


if __name__ == '__main__':
    main()
