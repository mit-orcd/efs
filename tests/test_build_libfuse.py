#!/usr/bin/env python3
"""`make libfuse` (scripts/deps/build_libfuse.sh) refuses and selects without
network, pip or Meson (D81); runs on the Mac too.

The script runs from a copy in a temporary tree (its own deps/), with stub
meson and ninja first on PATH (setup and ninja succeed, install fails), so a
regression cannot reach pip, the network or this checkout's deps/.
1. Refused inputs: a version below 3.17.4, a non-file:// LIBFUSE_REMOTE, a
   tarball without a pinned sha256, a pinned tarball with another sha256.
2. Prefix: /, $HOME, the tree, deps/ and a parent of the tree are refused; a
   non-empty directory without fuse3.pc is refused with and without FORCE; a
   good libfuse prefix is a no-op, an older one or another version refused.
3. A held lock is refused with the holder's pid.
4. Git route against a local repository: tags fuse-3.9.9, fuse-3.18.3 and
   fuse-3.19.0-rc1 make fuse-3.18.3 the latest, refused because its commit is
   not the checked table's; a new fuse-3.20.0 is "not in the checked table" and
   builds up to the install; a branch named like the tag is refused.
5. Tarball route (the copy's pin set to the fake tarball): checked, unpacked,
   built up to the install; LIBFUSE_FORCE=1 over a good prefix leaves it
   unchanged when the install fails, and no stage directory stays.
6. Makefile: deps/libfuse/lib/pkgconfig/fuse3.pc makes it the fuse prefix; an
   explicit EFS_FUSE_PREFIX wins, an empty one means the system fuse3.

Usage: python3 tests/test_build_libfuse.py"""
from pathlib import Path
import hashlib, io, os, shutil, subprocess, tarfile, tempfile
root = Path(__file__).resolve().parents[1]
PIN = 'df9e40ae927b73dc702d0bce7925c0c618af47ad0b13204fbf2be66e54d8528b'
CHECKED_3183 = '3dbcfce64ba0dd529cec7b94305662e7901a991b'
GIT_ENV = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE')}
GIT_ENV.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')


def git(repo, *args):
    return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-C', str(repo)] + list(args), check=True, capture_output=True, text=True,
                          env=GIT_ENV).stdout.strip()


with tempfile.TemporaryDirectory(prefix='efs-build-libfuse-') as d:
    d = Path(d).resolve()
    tree, tmp, home, stub = d / 'tree', d / 'tmp', d / 'home', d / 'stub'
    for p in (tree / 'scripts/deps', tree / 'deps', tmp, home, stub):
        p.mkdir(parents=True)
    script = tree / 'scripts/deps/build_libfuse.sh'
    shutil.copy(root / 'Makefile', tree / 'Makefile')
    (stub / 'meson').write_text('#!/bin/sh\necho "stub meson $1"\n[ "$1" = setup ] && exit 0\nexit 1\n')
    (stub / 'ninja').write_text('#!/bin/sh\necho "stub ninja"\n')
    for s in ('meson', 'ninja'):
        (stub / s).chmod(0o755)
    prefix = d / 'prefix'

    remote = d / 'remote'
    remote.mkdir()
    git(remote, 'init', '-q')
    for tag in ('fuse-3.9.9', 'fuse-3.18.3', 'fuse-3.19.0-rc1'):
        (remote / 'v').write_text(tag)
        git(remote, 'add', 'v')
        git(remote, 'commit', '-q', '-m', tag)
        git(remote, 'tag', '-a', '-m', tag, tag)
    c3183 = git(remote, 'rev-parse', 'fuse-3.18.3^{commit}')

    # The fake tarball and the copy's pin for it.
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        data = b'project fake\n'
        info = tarfile.TarInfo('fuse-3.17.4/meson.build')
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    fake = d / 'fuse-3.17.4.tar.gz'
    fake.write_bytes(buf.getvalue())
    fake_sha = hashlib.sha256(fake.read_bytes()).hexdigest()
    other = d / 'other' / 'fuse-3.17.4.tar.gz'
    other.parent.mkdir()
    other.write_bytes(b'not the release tarball\n')
    other_sha = hashlib.sha256(other.read_bytes()).hexdigest()
    text = (root / 'scripts/deps/build_libfuse.sh').read_text()
    assert text.count(PIN) == 1
    script.write_text(text.replace(PIN, fake_sha))

    def run(**env):
        e = {k: v for k, v in os.environ.items() if not k.startswith('LIBFUSE_')}
        e.update(TMPDIR=str(tmp), HOME=str(home), PATH='%s:%s' % (stub, os.environ['PATH']),
                 LIBFUSE_PREFIX=str(prefix), LIBFUSE_REMOTE='file://%s' % remote)
        e.update(env)
        p = subprocess.run(['bash', str(script)], env=e, capture_output=True, text=True, timeout=60)
        out = p.stdout + p.stderr
        assert not any(tmp.iterdir()), (env, out)
        assert not (tree / 'deps/.libfuse.lock').exists() and not (tree / 'deps/meson-venv').exists(), (env, out)
        assert not [x for x in d.iterdir() if x.name.startswith('.libfuse-stage-')], (env, out)
        return p.returncode, out

    def refused(want, **env):
        rc, out = run(**env)
        assert rc == 1 and want in out, (env, rc, out)
        return out

    def install_fails(**env):
        rc, out = run(**env)
        assert rc == 1 and 'stub meson setup' in out and 'stub ninja' in out \
            and 'meson install failed; %s is unchanged' % env.get('LIBFUSE_PREFIX', prefix) in out, (env, rc, out)
        return out

    # 1. Inputs.
    refused('libfuse 3.16.2 is below the minimum 3.17.4', LIBFUSE_VERSION='3.16.2')
    refused('LIBFUSE_REMOTE must be a file:// URL', LIBFUSE_REMOTE='https://example.invalid/libfuse.git')
    unpinned = d / 'fuse-3.18.3.tar.gz'
    unpinned.write_bytes(b'x')
    refused('no pinned sha256 for fuse-3.18.3.tar.gz', LIBFUSE_TARBALL=str(unpinned))
    refused('sha256 mismatch for %s: want %s, got %s' % (other, fake_sha, other_sha), LIBFUSE_TARBALL=str(other))
    assert not prefix.exists()

    # 2. Prefixes that are never a libfuse prefix.
    for p in ('/', str(home), str(tree), str(tree / 'deps'), str(d), str(tree / 'deps/../deps')):
        refused('or a parent of it; choose a directory of its own', LIBFUSE_PREFIX=p, LIBFUSE_FORCE='1')
    junk = d / 'junk'
    junk.mkdir()
    (junk / 'keep').write_text('x')
    for force in ('', '1'):
        refused('is not empty and holds no libfuse 3 (no lib/pkgconfig/fuse3.pc); remove it yourself',
                LIBFUSE_PREFIX=str(junk), LIBFUSE_FORCE=force)
    assert (junk / 'keep').read_text() == 'x'
    pc = prefix / 'lib/pkgconfig/fuse3.pc'
    pc.parent.mkdir(parents=True)
    pc.write_text('Name: fuse3\nVersion: 3.18.3\n')
    rc, out = run()
    assert rc == 0 and 'already holds libfuse 3.18.3' in out, out
    refused('holds libfuse 3.18.3, not 3.17.4', LIBFUSE_VERSION='3.17.4')
    pc.write_text('Name: fuse3\nVersion: 3.16.2\n')
    refused('holds libfuse 3.16.2, below the minimum 3.17.4')

    # 3. A held lock.
    lock = tree / 'deps/.libfuse.lock'
    lock.mkdir()
    (lock / 'pid').write_text('4242\n')
    e = {k: v for k, v in os.environ.items() if not k.startswith('LIBFUSE_')}
    p = subprocess.run(['bash', str(script)], env=dict(e, TMPDIR=str(tmp), LIBFUSE_PREFIX=str(d / 'p2')),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 1 and 'another make libfuse holds %s (pid 4242)' % lock in p.stderr, p.stderr
    shutil.rmtree(lock)

    # 4. Git route.
    shutil.rmtree(prefix)
    out = refused('fuse-3.18.3 resolves to %s, but the checked table says %s' % (c3183, CHECKED_3183))
    assert 'latest release in file://%s: fuse-3.18.3' % remote in out, out
    (remote / 'v').write_text('fuse-3.20.0')
    git(remote, 'commit', '-q', '-am', 'fuse-3.20.0')
    git(remote, 'tag', '-a', '-m', 'fuse-3.20.0', 'fuse-3.20.0')
    c3200 = git(remote, 'rev-parse', 'HEAD')
    out = install_fails()
    assert 'source: fuse-3.20.0 at commit %s' % c3200 in out and 'fuse-3.20.0 is not in the checked table' in out, out
    assert not prefix.exists(), out
    git(remote, 'branch', 'fuse-3.20.0', 'fuse-3.9.9')
    c399 = git(remote, 'rev-parse', 'fuse-3.9.9^{commit}')
    refused('the clone of fuse-3.20.0 is at %s, but the tag names %s' % (c399, c3200))

    # 5. Tarball route; FORCE over a good prefix that the failed install leaves as it was.
    out = install_fails(LIBFUSE_TARBALL=str(fake))
    assert 'source: %s (sha256 %s)' % (fake, fake_sha) in out, out
    pc.parent.mkdir(parents=True)
    pc.write_text('Name: fuse3\nVersion: 3.18.3\n')
    install_fails(LIBFUSE_TARBALL=str(fake), LIBFUSE_FORCE='1')
    assert pc.read_text() == 'Name: fuse3\nVersion: 3.18.3\n'
    empty = d / 'empty'
    empty.mkdir()
    install_fails(LIBFUSE_TARBALL=str(fake), LIBFUSE_PREFIX=str(empty))
    assert empty.is_dir() and not any(empty.iterdir())

# 6. Makefile auto-use, in a copy with a fake deps/libfuse.
with tempfile.TemporaryDirectory(prefix='efs-build-libfuse-mk-') as d:
    d = Path(d).resolve()
    shutil.copy(root / 'Makefile', d / 'Makefile')
    (d / 'show.mk').write_text('show-fuse-prefix:\n\t@echo "prefix=[$(EFS_FUSE_PREFIX)]"\n')
    show = ['make', '-s', '-C', str(d), '-f', 'Makefile', '-f', 'show.mk', 'show-fuse-prefix']  # make 3.81 has no --eval
    env = {k: v for k, v in os.environ.items() if k != 'EFS_FUSE_PREFIX'}

    def shown(*extra, **e):
        p = subprocess.run(show + list(extra), env=dict(env, **e), capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        return p.stdout.strip().splitlines()[-1]

    assert shown() == 'prefix=[]'
    pc = d / 'deps/libfuse/lib/pkgconfig/fuse3.pc'
    pc.parent.mkdir(parents=True)
    pc.write_text('Version: 3.18.3\n')
    assert shown() == 'prefix=[%s/deps/libfuse]' % d, shown()
    assert shown('EFS_FUSE_PREFIX=/opt/fuse') == 'prefix=[/opt/fuse]'
    assert shown(EFS_FUSE_PREFIX='') == 'prefix=[]'
print('build_libfuse: inputs, prefixes, lock, git route, tarball route, FORCE, Makefile auto-use PASS')
