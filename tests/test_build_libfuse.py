#!/usr/bin/env python3
"""`make libfuse` (scripts/deps/build_libfuse.sh) refuses and selects without
network or Meson (D81); runs on the Mac too.

1. LIBFUSE_VERSION below 3.17.4 is refused.
2. Offline route: a tarball without a pinned sha256 is refused; a pinned
   version whose tarball has another sha256 is refused with both values.
3. Git route against a local repository (LIBFUSE_REMOTE, tests only) with
   tags fuse-3.9.9, fuse-3.18.3 and fuse-3.19.0-rc1: "latest" is fuse-3.18.3
   (numeric order, rc excluded), and since its commit differs from the checked
   table the clone is refused before any build.
4. An existing prefix holding 3.18.3 is a no-op (exit 0); one holding 3.16.2
   or no libfuse is refused.
Each refusal exits 1 before meson runs and leaves nothing in TMPDIR.

Usage: python3 tests/test_build_libfuse.py"""
from pathlib import Path
import hashlib, os, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
script = root / 'scripts/deps/build_libfuse.sh'
PIN = 'df9e40ae927b73dc702d0bce7925c0c618af47ad0b13204fbf2be66e54d8528b'
CHECKED_3183 = '3dbcfce64ba0dd529cec7b94305662e7901a991b'


def git(repo, *args):
    subprocess.run(['git', '-C', str(repo)] + list(args), check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t',
                            GIT_COMMITTER_EMAIL='t@t'))


with tempfile.TemporaryDirectory(prefix='efs-build-libfuse-') as d:
    d = Path(d)
    tmp, prefix = d / 'tmp', d / 'prefix'
    tmp.mkdir()
    remote = d / 'remote'
    remote.mkdir()
    git(remote, 'init', '-q')
    for tag in ('fuse-3.9.9', 'fuse-3.18.3', 'fuse-3.19.0-rc1'):
        (remote / 'v').write_text(tag)
        git(remote, 'add', 'v')
        git(remote, 'commit', '-q', '-m', tag)
        git(remote, 'tag', '-a', '-m', tag, tag)
    head = subprocess.run(['git', '-C', str(remote), 'rev-parse', 'fuse-3.18.3^{commit}'], check=True,
                          capture_output=True, text=True).stdout.strip()

    def run(**env):
        e = {k: v for k, v in os.environ.items() if not k.startswith('LIBFUSE_')}
        e.update(TMPDIR=str(tmp), LIBFUSE_PREFIX=str(prefix), LIBFUSE_REMOTE='file://%s' % remote)
        e.update(env)
        p = subprocess.run(['bash', str(script)], env=e, capture_output=True, text=True, timeout=60)
        assert not any(tmp.iterdir()), (env, p.stdout + p.stderr)
        return p.returncode, p.stdout + p.stderr

    fake = d / 'fuse-3.17.4.tar.gz'
    fake.write_bytes(b'not the release tarball\n')
    unpinned = d / 'fuse-3.18.3.tar.gz'
    unpinned.write_bytes(b'x')
    refusals = [
        (dict(LIBFUSE_VERSION='3.16.2'), 'libfuse 3.16.2 is below the minimum 3.17.4'),
        (dict(LIBFUSE_TARBALL=str(unpinned)), 'no pinned sha256 for fuse-3.18.3.tar.gz'),
        (dict(LIBFUSE_TARBALL=str(fake)), 'sha256 mismatch for %s: want %s, got %s'
         % (fake, PIN, hashlib.sha256(fake.read_bytes()).hexdigest())),
        ({}, 'fuse-3.18.3 resolves to %s, but the checked table says %s' % (head, CHECKED_3183)),
    ]
    for env, want in refusals:
        rc, out = run(**env)
        assert rc == 1 and want in out and not prefix.exists(), (env, rc, out)
    assert 'latest release in file://%s: fuse-3.18.3' % remote in out, out

    pc = prefix / 'lib/pkgconfig'
    pc.mkdir(parents=True)
    (pc / 'fuse3.pc').write_text('Name: fuse3\nVersion: 3.18.3\n')
    rc, out = run()
    assert rc == 0 and 'already holds libfuse 3.18.3' in out, out
    rc, out = run(LIBFUSE_VERSION='3.17.4')
    assert rc == 1 and 'holds libfuse 3.18.3, not 3.17.4' in out, out
    (pc / 'fuse3.pc').write_text('Name: fuse3\nVersion: 3.16.2\n')
    rc, out = run()
    assert rc == 1 and 'holds libfuse 3.16.2, below the minimum 3.17.4' in out, out
    (pc / 'fuse3.pc').unlink()
    rc, out = run()
    assert rc == 1 and 'holds no libfuse 3' in out, out
print('build_libfuse: %d refusals, latest selection, prefix no-op PASS' % (len(refusals) + 3))
