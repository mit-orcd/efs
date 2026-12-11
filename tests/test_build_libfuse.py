#!/usr/bin/env python3
"""`make libfuse` (scripts/deps/build_libfuse.sh) refuses, selects, installs
and replaces without network, pip or Meson (D81); runs on the Mac too.

Every run uses a copy of the script in a temporary tree (its own deps/) with
stub meson, ninja and readelf first on PATH: the stub install writes fuse3.pc
and one library under DESTDIR, so a regression cannot reach pip, the network
or this checkout's deps/.
1. Refused inputs: a version below 3.18.0, a LIBFUSE_REMOTE that is not
   file://, a tarball of another version than the pin, a tarball without a
   pinned sha256, a pinned tarball with another sha256.
2. Prefix: /, $HOME, the tree, deps/, a parent of the tree and a path with ..
   are refused; a non-empty directory without fuse3.pc is refused; a directory
   holding a good fuse3.pc that make libfuse did not install is a no-op but is
   never replaced, with FORCE refused and both files still there.
3. A held lock is refused with the holder's pid and left in place.
4. Git route against a local repository: with tags fuse-3.9.9, fuse-3.17.9,
   fuse-3.18.3, fuse-3.19.0 and fuse-3.19.0-rc1 the default is the pin,
   scripts/deps/libfuse.version (3.18.3), refused here because its commit is
   not the checked table's; a newer fuse-3.18.4 does not move the default and
   installs only as LIBFUSE_VERSION=3.18.4, "not in the checked table", with
   its marker, naming EFS_FUSE_PREFIX; a prefix holding it is refused without
   that variable; LIBFUSE_VERSION=3.19.0 installs the newer series; a branch
   named like the tag is refused.
5. Tarball route with FORCE over the marked prefix: replaced (new version and
   marker, nothing left in deps/ or beside the prefix); a failed version check,
   a failed meson install and a failed final rename each leave the old prefix
   as it was; a marked prefix that also holds other entries is refused; an
   empty directory is used, kept empty when the rename fails, and a prefix that
   did not exist is not created by a failed rename. Each install reports
   whether the library links liburing (the io_uring transport).
6. Makefile: deps/libfuse is the default fuse prefix, built by the pc rule
   (`make libfuse`) when missing; an explicit EFS_FUSE_PREFIX wins, an empty
   one (the system fuse3) fails the build; a prefix whose own fuse3.pc is
   absent or names another version than the pin is refused.

Usage: python3 tests/test_build_libfuse.py"""
from pathlib import Path
import hashlib, io, os, shutil, subprocess, tarfile, tempfile
root = Path(__file__).resolve().parents[1]
PIN = '        none) ;;\n'
CHECKED_3183 = '3dbcfce64ba0dd529cec7b94305662e7901a991b'
GIT_ENV = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE')}
GIT_ENV.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
# meson setup BUILD SRC --prefix=P ...: remembers P and the version; meson install -C BUILD --destdir D:
# writes D/P/lib/pkgconfig/fuse3.pc and D/P/lib/libfuse3.so.VERSION (STUB_INSTALL_FAIL, STUB_PC_VERSION).
STUB_MESON = r'''#!/bin/sh
case $1 in
setup)
    mkdir -p "$2"; basename "$3" | sed 's/^fuse-//' > "$2/version"
    for a in "$@"; do case $a in --prefix=*) echo "${a#--prefix=}" > "$2/prefix" ;; esac; done
    echo "stub meson setup" ;;
install)
    [ -z "$STUB_INSTALL_FAIL" ] || exit 1
    p=$(cat "$3/prefix"); v=${STUB_PC_VERSION:-$(cat "$3/version")}
    mkdir -p "$5$p/lib/pkgconfig"
    printf 'prefix=%s\nlibdir=${prefix}/lib\nName: fuse3\nDescription: stub\nVersion: %s\nLibs: -L${libdir} -lfuse3\n' "$p" "$v" > "$5$p/lib/pkgconfig/fuse3.pc"
    echo "stub library $v" > "$5$p/lib/libfuse3.so.$v"
    ln -s "libfuse3.so.$v" "$5$p/lib/libfuse3.so.4" ;;
*) exit 2 ;;
esac
'''
STUB_READELF = ('#!/bin/sh\n[ -z "$STUB_URING" ] || echo " 0x0000000000000001 (NEEDED)             Shared library: [liburing.so.2]"\n'
                'echo " 0x000000000000000e (SONAME)             Library soname: [libfuse3.so.4]"\n')
# Fails only the final rename of the staged install into place.
STUB_MV = '#!/bin/sh\ncase $1 in *.libfuse-stage-*/old) ;; *.libfuse-stage-*) exit 1 ;; esac\nexec /bin/mv "$@"\n'


def git(repo, *args):
    return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-C', str(repo)] + list(args), check=True, capture_output=True, text=True,
                          env=GIT_ENV).stdout.strip()


def tree_of(p):
    return sorted((str(x.relative_to(p)), x.read_text() if x.is_file() and not x.is_symlink() else '')
                  for x in p.rglob('*'))


with tempfile.TemporaryDirectory(prefix='efs-build-libfuse-') as d:
    d = Path(d).resolve()
    tree, tmp, home, stub, mvstub = d / 'tree', d / 'tmp', d / 'home', d / 'stub', d / 'mvstub'
    for p in (tree / 'scripts/deps', tree / 'deps', tmp, home, stub, mvstub):
        p.mkdir(parents=True)
    script = tree / 'scripts/deps/build_libfuse.sh'
    shutil.copy(root / 'scripts/deps/libfuse.version', tree / 'scripts/deps')
    for path, text in ((stub / 'meson', STUB_MESON), (stub / 'ninja', '#!/bin/sh\necho "stub ninja"\n'),
                       (stub / 'readelf', STUB_READELF), (mvstub / 'mv', STUB_MV)):
        path.write_text(text)
        path.chmod(0o755)
    prefix = d / 'prefix'

    remote = d / 'remote'
    remote.mkdir()
    git(remote, 'init', '-q')
    for tag in ('fuse-3.9.9', 'fuse-3.17.9', 'fuse-3.18.3', 'fuse-3.19.0', 'fuse-3.19.0-rc1'):
        (remote / 'v').write_text(tag)
        git(remote, 'add', 'v')
        git(remote, 'commit', '-q', '-m', tag)
        git(remote, 'tag', '-a', '-m', tag, tag)
    c3183 = git(remote, 'rev-parse', 'fuse-3.18.3^{commit}')

    # The fake tarball and the copy's pin for it.
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        data = b'project fake\n'
        info = tarfile.TarInfo('fuse-3.18.3/meson.build')
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    fake = d / 'fuse-3.18.3.tar.gz'
    fake.write_bytes(buf.getvalue())
    fake_sha = hashlib.sha256(fake.read_bytes()).hexdigest()
    other = d / 'other' / 'fuse-3.18.3.tar.gz'
    other.parent.mkdir()
    other.write_bytes(b'not the release tarball\n')
    other_sha = hashlib.sha256(other.read_bytes()).hexdigest()
    text = (root / 'scripts/deps/build_libfuse.sh').read_text()
    assert text.count(PIN) == 1
    script.write_text(text.replace(PIN, '        3.18.3) echo %s ;;\n' % fake_sha))

    def run(clean=True, path=str(stub), **env):
        e = {k: v for k, v in os.environ.items() if not k.startswith(('LIBFUSE_', 'STUB_'))}
        e.update(TMPDIR=str(tmp), HOME=str(home), PATH='%s:%s' % (path, os.environ['PATH']),
                 LIBFUSE_PREFIX=str(prefix), LIBFUSE_REMOTE='file://%s' % remote)
        e.update(env)
        p = subprocess.run(['bash', str(script)], env=e, capture_output=True, text=True, timeout=60)
        out = p.stdout + p.stderr
        assert not any(tmp.iterdir()), (env, out)
        assert not [x for x in d.iterdir() if x.name.startswith('.libfuse-stage-')], (env, out)
        if clean:
            assert not any((tree / 'deps').iterdir()), (env, out)
        return p.returncode, out

    def refused(want, **env):
        rc, out = run(**env)
        assert rc == 1 and want in out, (env, rc, out)
        return out

    def installed(at, version, **env):
        rc, out = run(LIBFUSE_PREFIX=str(at), **env)
        assert rc == 0 and 'installed fuse3 %s in %s' % (version, at) in out, (env, rc, out)
        assert 'library %s/lib/libfuse3.so.%s soname libfuse3.so.4 sha256' % (at, version) in out, out
        assert 'make needs EFS_FUSE_PREFIX=%s to build against it' % at in out, out
        uring = ('built (the library links liburing)' if env.get('STUB_URING') else
                 'not built (no liburing in the library; install the liburing development files')
        assert 'io_uring transport: %s' % uring in out, out
        assert 'Version: %s\n' % version in (at / 'lib/pkgconfig/fuse3.pc').read_text()
        return out

    # 1. Inputs.
    refused('libfuse 3.16.2 is below the minimum 3.18.0', LIBFUSE_VERSION='3.16.2')
    refused('libfuse 3.17.9 is below the minimum 3.18.0', LIBFUSE_VERSION='3.17.9')
    refused('LIBFUSE_REMOTE must be a file:// URL', LIBFUSE_REMOTE=str(remote))
    unpinned = d / 'fuse-3.18.9.tar.gz'
    unpinned.write_bytes(b'x')
    refused('the tarball is libfuse 3.18.9, but 3.18.3 is wanted', LIBFUSE_TARBALL=str(unpinned))
    refused('no pinned sha256 for fuse-3.18.9.tar.gz', LIBFUSE_TARBALL=str(unpinned), LIBFUSE_VERSION='3.18.9')
    refused('libfuse 3.17.4 is below the minimum 3.18.0', LIBFUSE_TARBALL=str(d / 'fuse-3.17.4.tar.gz'))
    refused('sha256 mismatch for %s: want %s, got %s' % (other, fake_sha, other_sha), LIBFUSE_TARBALL=str(other))
    assert not prefix.exists()

    # 2. Prefixes that are never replaced.
    for p in ('/', str(home), str(tree), str(tree / 'deps'), str(d)):
        refused('or a parent of it; choose a directory of its own', LIBFUSE_PREFIX=p, LIBFUSE_FORCE='1')
    refused('has a . or .. component', LIBFUSE_PREFIX=str(tree / 'deps/../deps'), LIBFUSE_FORCE='1')
    junk = d / 'junk'
    junk.mkdir()
    (junk / 'keep').write_text('x')
    refused('is not empty and holds no libfuse 3 (no lib/pkgconfig/fuse3.pc); remove it yourself', LIBFUSE_PREFIX=str(junk))
    refused('was not installed by make libfuse (no .efs-libfuse)', LIBFUSE_PREFIX=str(junk), LIBFUSE_FORCE='1')
    shared = d / 'shared'
    pc = shared / 'lib/pkgconfig/fuse3.pc'
    pc.parent.mkdir(parents=True)
    pc.write_text('Name: fuse3\nVersion: 3.18.3\n')
    (shared / 'bin').mkdir()
    (shared / 'bin/other-tool').write_text('keep')
    before = tree_of(shared)
    rc, out = run(LIBFUSE_PREFIX=str(shared))
    assert rc == 0 and 'already holds libfuse 3.18.3' in out and 'did not install it' in out, out
    refused('was not installed by make libfuse (no .efs-libfuse)', LIBFUSE_PREFIX=str(shared), LIBFUSE_FORCE='1')
    refused('holds libfuse 3.18.3, not 3.18.4; make libfuse did not install it', LIBFUSE_PREFIX=str(shared),
            LIBFUSE_VERSION='3.18.4')
    pc.write_text('Name: fuse3\nVersion: 3.16.2\n')
    refused('holds libfuse 3.16.2, not 3.18.3', LIBFUSE_PREFIX=str(shared))
    pc.write_text('Name: fuse3\nVersion: 3.18.4\n')
    refused('holds libfuse 3.18.4, not 3.18.3', LIBFUSE_PREFIX=str(shared))
    pc.write_text('Name: fuse3\nVersion: 3.18.3\n')
    assert tree_of(shared) == before

    # 3. A held lock.
    lock = tree / 'deps/.libfuse.lock'
    lock.mkdir()
    (lock / 'pid').write_text('4242\n')
    rc, out = run(clean=False)
    assert rc == 1 and 'another make libfuse holds %s (pid 4242)' % lock in out, out
    assert (lock / 'pid').read_text() == '4242\n'
    shutil.rmtree(lock)

    # 4. Git route.
    out = refused('fuse-3.18.3 resolves to %s, but the checked table says %s' % (c3183, CHECKED_3183))
    assert 'source: fuse-3.18.3 at commit %s' % c3183 in out, out   # the pin, not the newer fuse-3.19.0
    (remote / 'v').write_text('fuse-3.18.4')
    git(remote, 'commit', '-q', '-am', 'fuse-3.18.4')
    git(remote, 'tag', '-a', '-m', 'fuse-3.18.4', 'fuse-3.18.4')
    c3184 = git(remote, 'rev-parse', 'HEAD')
    refused('the checked table says %s' % CHECKED_3183)   # still the default
    refused('cannot move the new install into %s' % prefix, path='%s:%s' % (mvstub, stub), LIBFUSE_VERSION='3.18.4')
    assert not prefix.exists()
    out = installed(prefix, '3.18.4', LIBFUSE_VERSION='3.18.4')
    assert 'source: fuse-3.18.4 at commit %s' % c3184 in out and 'fuse-3.18.4 is not in the checked table' in out, out
    assert (prefix / '.efs-libfuse').read_text() == 'fuse-3.18.4 commit %s\n' % c3184
    refused('holds libfuse 3.18.4, not 3.18.3; LIBFUSE_FORCE=1 replaces it')
    git(remote, 'branch', 'fuse-3.18.4', 'fuse-3.9.9')
    c399 = git(remote, 'rev-parse', 'fuse-3.9.9^{commit}')
    refused('the clone of fuse-3.18.4 is at %s, but the tag names %s' % (c399, c3184), LIBFUSE_PREFIX=str(d / 'p3'),
            LIBFUSE_VERSION='3.18.4')

    # 5. Tarball route, FORCE over the marked prefix, and the failures that keep it.
    # make exports PKG_CONFIG_PATH with the old prefix (deps/libfuse in use): the staged check must not read it.
    out = installed(prefix, '3.18.3', LIBFUSE_TARBALL=str(fake), LIBFUSE_FORCE='1',
                    PKG_CONFIG_PATH=str(prefix / 'lib/pkgconfig'))
    assert 'LIBFUSE_FORCE=1: replacing %s (held libfuse 3.18.4)' % prefix in out, out
    assert (prefix / '.efs-libfuse').read_text() == 'fuse-3.18.3 tarball sha256 %s\n' % fake_sha
    assert not (prefix / 'lib/libfuse3.so.3.18.4').exists()
    kept = tree_of(prefix)
    (prefix / 'bin').mkdir()
    (prefix / 'bin/later-tool').write_text('keep')
    refused('holds more than make libfuse installed (bin); LIBFUSE_FORCE will not replace it', LIBFUSE_TARBALL=str(fake),
            LIBFUSE_FORCE='1')
    shutil.rmtree(prefix / 'bin')
    assert tree_of(prefix) == kept
    refused('installed version 3.99.0, want 3.18.3; %s is unchanged' % prefix, LIBFUSE_TARBALL=str(fake),
            LIBFUSE_FORCE='1', STUB_PC_VERSION='3.99.0')
    refused('meson install failed; %s is unchanged' % prefix, LIBFUSE_TARBALL=str(fake), LIBFUSE_FORCE='1',
            STUB_INSTALL_FAIL='1')
    refused('cannot move the new install into %s; %s is unchanged' % (prefix, prefix), LIBFUSE_TARBALL=str(fake),
            LIBFUSE_FORCE='1', path='%s:%s' % (mvstub, stub))
    assert tree_of(prefix) == kept
    empty = d / 'empty'
    empty.mkdir()
    refused('cannot move the new install into %s' % empty, LIBFUSE_TARBALL=str(fake), LIBFUSE_PREFIX=str(empty),
            path='%s:%s' % (mvstub, stub))
    assert empty.is_dir() and not any(empty.iterdir())
    installed(empty, '3.18.3', LIBFUSE_TARBALL=str(fake))
    git(remote, 'branch', '-D', 'fuse-3.18.4')
    installed(empty, '3.19.0', LIBFUSE_VERSION='3.19.0', LIBFUSE_FORCE='1', STUB_URING='1')

# 6. Makefile auto-use, in a copy with a fake deps/libfuse.
with tempfile.TemporaryDirectory(prefix='efs-build-libfuse-mk-') as d:
    d = Path(d).resolve()
    shutil.copy(root / 'Makefile', d / 'Makefile')
    (d / 'scripts/deps').mkdir(parents=True)
    shutil.copy(root / 'scripts/deps/libfuse.version', d / 'scripts/deps')
    (d / 'show.mk').write_text('show-fuse-prefix:\n\t@echo "prefix=[$(EFS_FUSE_PREFIX)]"\n')
    show = ['make', '-s', '-C', str(d), '-f', 'Makefile', '-f', 'show.mk', 'show-fuse-prefix']  # make 3.81 has no --eval
    env = {k: v for k, v in os.environ.items() if k not in ('EFS_FUSE_PREFIX', 'LIBFUSE_VERSION', 'MAKEFLAGS', 'MAKEOVERRIDES')}

    def shown(*extra, **e):
        p = subprocess.run(show + list(extra), env=dict(env, **e), capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        return p.stdout.strip().splitlines()[-1]

    assert shown() == 'prefix=[%s/deps/libfuse]' % d, shown()   # the default, with no deps/ yet
    mk = (d / 'Makefile').read_text()
    assert 'atleast-version' not in mk
    # Every recipe that uses FUSE_CFLAGS/FUSE_LIBS belongs to efs-fuse or a FUSE_TARGETS member (order-only
    # prerequisite on the pc rule), so a fresh `make -jN` of any one of them builds libfuse first.
    lines = mk.split('\n')
    listed = set(mk.split('FUSE_TARGETS = ')[1].split('\n\n')[0].replace('\\\n', ' ').split())
    for i, l in enumerate(lines):
        if l.startswith('\t') and ('$(FUSE_CFLAGS)' in l or '$(FUSE_LIBS)' in l):
            j = i
            while not (lines[j] and not lines[j].startswith('\t') and ':' in lines[j]):
                j -= 1
            tgt = lines[j].split(':')[0].strip()
            assert tgt == 'efs-fuse' or tgt in listed, ('fuse recipe without the libfuse prerequisite', tgt)
    assert '$(FUSE_TARGETS): | $(FUSE_DEFAULT_PREFIX)/lib/pkgconfig/fuse3.pc' in mk
    pc = d / 'deps/libfuse/lib/pkgconfig/fuse3.pc'
    pc.parent.mkdir(parents=True)
    pc.write_text('Version: 3.18.3\n')
    assert shown() == 'prefix=[%s/deps/libfuse]' % d, shown()
    assert shown('EFS_FUSE_PREFIX=/opt/fuse') == 'prefix=[/opt/fuse]'

    def failed(want, *args, **e):
        p = subprocess.run(show + list(args), env=dict(env, **e), capture_output=True, text=True, timeout=60)
        assert p.returncode and want in p.stderr, (args, e, p.returncode, p.stderr)

    failed('EFS_FUSE_PREFIX is empty: efs never builds against the system fuse3', 'EFS_FUSE_PREFIX=')
    failed('EFS_FUSE_PREFIX is empty', EFS_FUSE_PREFIX='')
    # The check every fuse compile expands. It reads the prefix's own fuse3.pc, so a system one never answers.
    (d / 'show.mk').write_text('show-fuse-prefix:\n\t@: $(FUSE_CFLAGS)\n\t@echo ok\n')
    assert shown() == 'ok'
    other = d / 'other'
    failed('efs needs libfuse 3.18.3, but %s holds no fuse3.pc' % other, 'EFS_FUSE_PREFIX=%s' % other)
    (other / 'lib64/pkgconfig').mkdir(parents=True)
    (other / 'lib64/pkgconfig/fuse3.pc').write_text('Version: 3.18.2\n')
    failed('efs needs libfuse 3.18.3, but %s holds 3.18.2' % other, 'EFS_FUSE_PREFIX=%s' % other)
    assert shown('EFS_FUSE_PREFIX=%s' % other, 'LIBFUSE_VERSION=3.18.2') == 'ok'   # only when asked by name
    pc.write_text('Version: 3.18.4\n')
    failed('holds 3.18.4; run: make libfuse LIBFUSE_VERSION=3.18.3 LIBFUSE_FORCE=1')
    pc.unlink()
    assert shown() == 'ok'   # a missing deps/libfuse is the pc rule's to build
print('build_libfuse: inputs, prefixes, marker, lock, git route, tarball route, FORCE replace and its failures, '
      'Makefile pin and prefix refusals PASS')
