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
6. Makefile: the host's fixed directory <root>/<pin> is the default fuse
   prefix (first root holding it); an explicit EFS_FUSE_PREFIX wins, an empty
   one (the system fuse3) fails the build; a prefix whose own fuse3.pc is
   absent or names another version than the pin is refused (not by make -n).
7. scripts/deploy-libfuse.sh builds the pin into <root>/<version> once, reports
   it with fusermount3 and kernel, and does nothing the second time.

Usage: python3 tests/test_build_libfuse.py"""
from pathlib import Path
import hashlib, io, os, shutil, subprocess, tarfile, tempfile
root = Path(__file__).resolve().parents[1]
PIN = '        3.18.3) echo bcd19582c5e30f7fe45dd86a5540e998590aa01903afc7ebcbeea6c8ac5421ee ;;\n'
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
        assert "any other needs EFS_FUSE_PREFIX=%s" % at in out, out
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
    assert (prefix / '.efs-libfuse').read_text() == 'fuse-3.18.4 commit %s\nio_uring=no\n' % c3184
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
    assert (prefix / '.efs-libfuse').read_text() == 'fuse-3.18.3 tarball sha256 %s\nio_uring=no\n' % fake_sha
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
    assert (empty / '.efs-libfuse').read_text().endswith('\nio_uring=yes\n')   # what efs-fuse --version prints

# 6. Makefile: the host's fixed directory <root>/<pin> is the default fuse prefix (the first root that
# holds it, else the first root), built by scripts/deploy-libfuse.sh, never by the tree; an explicit
# EFS_FUSE_PREFIX wins, an empty one (the system fuse3) fails the build; a prefix whose own fuse3.pc is
# absent or names another version than the pin is refused (not by make -n).
with tempfile.TemporaryDirectory(prefix='efs-build-libfuse-mk-') as d:
    d = Path(d).resolve()
    shutil.copy(root / 'Makefile', d / 'Makefile')
    (d / 'scripts/deps').mkdir(parents=True)
    shutil.copy(root / 'scripts/deps/libfuse.version', d / 'scripts/deps')
    pin = (d / 'scripts/deps/libfuse.version').read_text().strip()
    r1, r2 = d / 'r1', d / 'r2'
    (d / 'show.mk').write_text('show-fuse-prefix:\n\t@echo "prefix=[$(EFS_FUSE_PREFIX)]"\ncheck-fuse:\n\t@: $(FUSE_CFLAGS)\n\t@echo ok\n')
    base = ['make', '-s', '-C', str(d), '-f', 'Makefile', '-f', 'show.mk']  # make 3.81 has no --eval
    env = {k: v for k, v in os.environ.items() if k not in ('EFS_FUSE_PREFIX', 'LIBFUSE_VERSION', 'MAKEFLAGS', 'MAKEOVERRIDES')}
    env['FUSE_ROOTS'] = '%s %s' % (r1, r2)

    def mk(target, *extra, **e):
        p = subprocess.run(base + [target] + list(extra), env=dict(env, **e), capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout.strip(), p.stderr

    def shown(*extra, **e):
        rc, out, err = mk('show-fuse-prefix', *extra, **e)
        assert rc == 0, err
        return out.splitlines()[-1]

    def failed(want, *args, target='check-fuse', **e):
        rc, out, err = mk(target, *args, **e)
        assert rc and want in err, (args, e, rc, err)

    def fixed(r, v=pin, version=None):
        pc = r / v / 'lib/pkgconfig/fuse3.pc'
        pc.parent.mkdir(parents=True, exist_ok=True)
        pc.write_text('Version: %s\n' % (version or v))

    mkt = (d / 'Makefile').read_text()
    assert 'atleast-version' not in mkt and 'deps/libfuse' not in mkt.split('# fuse3 is always')[1].split('FUSE_CFLAGS =')[0].replace('deps/libfuse.version', '')
    assert shown() == 'prefix=[%s/%s]' % (r1, pin)                         # nothing deployed: the first root
    failed('efs needs libfuse %s, but %s/%s holds no fuse3.pc; on this host run: scripts/deploy-libfuse.sh' % (pin, r1, pin))
    assert mk('check-fuse', '-n')[0] == 0                                  # a dry run builds nothing
    fixed(r2)
    assert shown() == 'prefix=[%s/%s]' % (r2, pin) and mk('check-fuse')[1] == 'ok'
    fixed(r1)
    assert shown() == 'prefix=[%s/%s]' % (r1, pin)                         # both: the first root
    assert shown('EFS_FUSE_PREFIX=/opt/fuse') == 'prefix=[/opt/fuse]'
    (d / 'show.mk').write_text((d / 'show.mk').read_text() + 'show-libs:\n\t@echo "$(FUSE_LIBS)"\n')
    libs = mk('show-libs', 'EFS_FUSE_PREFIX=/opt/fuse')[1]   # the local root first, never lib64
    assert ('-Wl,-rpath,/data1/efs/libfuse/%s/lib -Wl,-rpath,/opt/fuse/lib' % pin) in libs and 'lib64' not in libs.replace('-L', ''), libs
    failed('EFS_FUSE_PREFIX is empty: efs never builds against the system fuse3', 'EFS_FUSE_PREFIX=', target='show-fuse-prefix')
    failed('EFS_FUSE_PREFIX is empty', target='show-fuse-prefix', EFS_FUSE_PREFIX='')
    # The check every fuse compile expands. It reads the prefix's own fuse3.pc, so a system one never answers.
    other = d / 'other'
    failed('efs needs libfuse %s, but %s holds no fuse3.pc' % (pin, other), 'EFS_FUSE_PREFIX=%s' % other)
    (other / 'lib/pkgconfig').mkdir(parents=True)
    (other / 'lib/pkgconfig/fuse3.pc').write_text('Version: 3.18.2\n')
    failed('efs needs libfuse %s, but %s holds 3.18.2' % (pin, other), 'EFS_FUSE_PREFIX=%s' % other)
    assert mk('check-fuse', 'EFS_FUSE_PREFIX=%s' % other, 'LIBFUSE_VERSION=3.18.2')[1] == 'ok'   # only when asked by name
    fixed(r1, version='3.18.4')
    failed('%s/%s holds 3.18.4' % (r1, pin))

# 7. scripts/deploy-libfuse.sh: builds the pin into <root>/<version> once, reports version, path,
# fusermount3 and kernel, and does nothing the second time; a wrong version is not claimed.
with tempfile.TemporaryDirectory(prefix='efs-deploy-libfuse-') as d:
    d = Path(d).resolve()
    tree = d / 'tree'
    (tree / 'scripts/deps').mkdir(parents=True)
    for n in ('scripts/deploy-libfuse.sh', 'scripts/deps/libfuse.version'):
        shutil.copy(root / n, tree / n)
    (tree / 'scripts/deps/build_libfuse.sh').write_text(
        (root / 'scripts/deps/build_libfuse.sh').read_text().replace(PIN, '        3.18.3) echo %s ;;\n' % fake_sha))
    fake = d / 'fuse-3.18.3.tar.gz'
    fake.write_bytes(buf.getvalue())
    stub = d / 'stub'
    stub.mkdir()
    for n, body in (('meson', STUB_MESON), ('ninja', '#!/bin/sh\necho "stub ninja"\n'), ('readelf', STUB_READELF),
                    ('fusermount3', '#!/bin/sh\necho "fusermount3 version: 3.99.9"\n')):
        (stub / n).write_text(body)
        (stub / n).chmod(0o755)
    (d / 'tmp').mkdir()
    (d / 'home').mkdir()

    def deploy(**e):
        env = {k: v for k, v in os.environ.items() if not k.startswith(('LIBFUSE_', 'STUB_'))}
        env.update(TMPDIR=str(d / 'tmp'), HOME=str(d / 'home'), PATH='%s:%s' % (stub, os.environ['PATH']),
                   LIBFUSE_ROOT=str(d / 'root'), LIBFUSE_TARBALL=str(fake))
        env.update(e)
        p = subprocess.run(['bash', str(tree / 'scripts/deploy-libfuse.sh')], env=env, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr
    rc, out = deploy()
    want = d / 'root/3.18.3'
    assert rc == 0 and 'libfuse 3.18.3 at %s io_uring=no\n' % want in out and 'no io_uring transport: -o io_uring is refused here' in out, out
    assert 'fusermount3 fusermount3 version: 3.99.9' in out and 'kernel %s' % os.uname().release in out and '(recorded, not pinned)' in out, out
    assert (want / '.efs-libfuse').is_file() and 'Version: 3.18.3\n' in (want / 'lib/pkgconfig/fuse3.pc').read_text()
    rc, out = deploy()
    assert rc == 0 and 'nothing to do' in out and 'libfuse 3.18.3 at %s io_uring=no\n' % want in out, out
    marker = (want / '.efs-libfuse')
    marker.write_text(marker.read_text().split('\nio_uring=')[0] + '\n')   # a marker from before the line existed
    rc, out = deploy(STUB_URING='1')
    assert rc == 0 and 'io_uring=yes\n' in out and marker.read_text().endswith('\nio_uring=yes\n'), out
    rc, out = deploy(LIBFUSE_ROOT=str(marker))   # a root that cannot be made
    assert rc == 1 and 'create %s with this host' % marker in out and 'sudo mkdir -p' in out, out
    rc, out = deploy(LIBFUSE_VERSION='3.18.9')   # another version needs its own pinned tarball: refused, nothing written
    assert rc == 1 and not (d / 'root/3.18.9').exists(), out
# 8. A built efs-fuse in this tree (Linux, after make): its RUNPATH lists the local root first.
efs_fuse = root / 'efs-fuse'
if efs_fuse.is_file() and shutil.which('readelf'):
    dyn = subprocess.run(['readelf', '-d', str(efs_fuse)], capture_output=True, text=True).stdout
    runpath = [l.split('[')[1].rstrip(']') for l in dyn.splitlines() if '(RUNPATH)' in l or '(RPATH)' in l]
    pin = (root / 'scripts/deps/libfuse.version').read_text().strip()
    assert runpath and runpath[0].split(':')[0] == '/data1/efs/libfuse/%s/lib' % pin, runpath
print('build_libfuse: inputs, prefixes, marker, lock, git route, tarball route, FORCE replace and its failures, '
      'Makefile pin and prefix refusals, deploy script PASS')
