#!/usr/bin/env python3
"""scripts/deps/build_libfuse.sh refuses before it unpacks or builds (D81).

With a fake tarball (no Meson needed, runs on the Mac too): an unknown
version, a missing EFS_DEPS_SRC, an existing PREFIX, a relative PREFIX and a
tarball whose sha256 differs from the pinned one each exit 1 with their
message, and nothing is created under PREFIX or TMPDIR.

Usage: python3 tests/test_build_libfuse.py"""
from pathlib import Path
import hashlib, os, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
script = root / 'scripts/deps/build_libfuse.sh'
PINNED = 'df9e40ae927b73dc702d0bce7925c0c618af47ad0b13204fbf2be66e54d8528b'

with tempfile.TemporaryDirectory(prefix='efs-build-libfuse-') as d:
    d = Path(d)
    src, tmp = d / 'src', d / 'tmp'
    src.mkdir()
    tmp.mkdir()
    fake = src / 'fuse-3.17.4.tar.gz'
    fake.write_bytes(b'not the release tarball\n')
    fake_sha = hashlib.sha256(fake.read_bytes()).hexdigest()
    prefix = d / 'prefix'

    def run(args, deps_src=str(src)):
        env = dict(os.environ, TMPDIR=str(tmp))
        env.pop('EFS_DEPS_SRC', None)
        if deps_src is not None:
            env['EFS_DEPS_SRC'] = deps_src
        p = subprocess.run(['bash', str(script)] + args, env=env, capture_output=True, text=True, timeout=30)
        return p.returncode, p.stdout + p.stderr

    cases = [
        (['3.16.2', str(prefix)], str(src), 'version 3.16.2 is not in the pinned table'),
        (['3.17.4', str(prefix)], None, 'EFS_DEPS_SRC is not set'),
        (['3.17.4', 'relative/prefix'], str(src), 'PREFIX must be an absolute path'),
        (['3.17.4', str(d)], str(src), 'PREFIX %s already exists' % d),
        (['3.17.4', str(prefix)], str(src), 'sha256 mismatch for %s: want %s, got %s' % (fake, PINNED, fake_sha)),
    ]
    for args, deps_src, want in cases:
        rc, out = run(args, deps_src)
        assert rc == 1 and want in out, (args, rc, out)
        assert not prefix.exists() and not any(tmp.iterdir()), (args, out)
    # Missing tarball: refused, nothing fetched without --fetch.
    fake.unlink()
    rc, out = run(['3.17.4', str(prefix)])
    assert rc == 1 and 'fuse-3.17.4.tar.gz not found' in out, out
    assert not any(src.iterdir()), out
print('build_libfuse refusals: %d cases PASS' % (len(cases) + 1))
