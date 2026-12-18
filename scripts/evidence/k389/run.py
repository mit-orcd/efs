"""Opt-in K389 pin-only abort regression. Exit 1 only for the pinned failure."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

PIN = '546faae330c1667bed99b148f196246199818a05'
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def sources(work):
    yield 'retry.c'
    for folder, names in (
        ('src/meta', 'append_plan dir_layout dir_spread expiry lock metadata name_index '
                     'pack_mapping put_orphan put_ticket session txn delegation'),
        ('src/kv', 'kv_mem kv_key kv_lsm kv_compact kv_wal kv_seg kv_snap'),
        ('src/common', 'publication publication_ack common request_receipt record_decode '
                       'protocol packed_segment pack_ledger placement batch_obs telemetry checksum'),
        ('src/sim', 'opid'), ('src/data', 'erasure'),
        ('deps/blake3', 'blake3 blake3_dispatch blake3_portable'),
    ):
        for name in names.split():
            yield f'{folder}/{name}.c'
    for path in sorted((work / 'src/meta/meta_apply').glob('*.c')):
        yield str(path.relative_to(work))


def run(work):
    archive = work / 'source.tar'
    subprocess.run(['git', 'archive', '--format=tar', '-o', archive, PIN, 'include',
                    'src', 'tests/test_pub_stage.c', 'deps/blake3'], cwd=ROOT, check=True)
    subprocess.run(['tar', '-xf', archive], cwd=work, check=True)
    (work / 'retry.c').write_bytes((HERE / 'retry.c').read_bytes())
    (work / 'replay.inc').write_bytes((HERE / 'replay.inc').read_bytes())
    strip = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
    # This fixture links only the portable BLAKE3 objects on every architecture.
    cmd = ['cc', '-std=gnu11', '-O0', '-D_GNU_SOURCE', '-pthread', '-Iinclude', '-Isrc/meta',
           '-Ideps/blake3', '-DBLAKE3_USE_NEON=0', '-DBLAKE3_NO_SSE2', '-DBLAKE3_NO_SSE41',
           '-DBLAKE3_NO_AVX2', '-DBLAKE3_NO_AVX512', '-ffunction-sections', '-fdata-sections',
           strip, *sources(work), '-o', 'retry']
    print('pin', PIN, 'build', *cmd, flush=True)
    subprocess.run(cmd, cwd=work, check=True, timeout=120)
    print('binary SHA256', sha256((work / 'retry').read_bytes()).hexdigest(), flush=True)
    subprocess.run(['./retry', 'replay'], cwd=work, check=True, timeout=90)
    subprocess.run(['./retry', 'suite'], cwd=work, check=True, timeout=30)
    result = subprocess.run(['./retry'], cwd=work, capture_output=True, text=True, timeout=30)
    print(result.stdout, end='')
    print(result.stderr, end='', file=sys.stderr)
    expected = []
    for seq in (7, 9):
        for staged, conflicts in ((0, 0), (1, 0), (2, 0), (0, 2)):
            accepted = 2 if seq == 9 else 2 - staged
            expected.append(f'staged={staged} conflicts={conflicts} seq={seq} '
                            f'accepted={accepted} both_visible={int(accepted == 2)}')
    expected.append('control_failures=0 republications=2')
    failures = [f'FAIL K389 seq7 republished staged=0 conflicts={n}' for n in (0, 2)]
    if (result.returncode != 1 or result.stdout.splitlines() != expected or
            result.stderr.splitlines() != failures):
        raise RuntimeError(f'unexpected retry result (native exit {result.returncode})')
    return result.returncode


if __name__ == '__main__':
    try:
        with tempfile.TemporaryDirectory(prefix='k389-') as tmp:
            sys.exit(run(Path(tmp)))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print('K389 control or build error', exc, file=sys.stderr)
        sys.exit(2)
