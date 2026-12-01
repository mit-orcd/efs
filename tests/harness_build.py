"""Run-local builds for the generated PUT-window and node-waiter harnesses."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(value):
    return digest(json.dumps(value, sort_keys=True).encode())


def tool_identity(path):
    p = Path(path).resolve(strict=True)
    s = p.stat()
    return str(p), s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def compiler_probe(command, stream):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise ValueError('compiler probe failed')
    return getattr(result, stream)


def link_inputs(command, collect_args):
    """Resolve the native GCC driver's implicit libraries with its linker."""
    linker = shutil.which(compiler_probe([command[0], '-print-prog-name=ld'],
                                         'stdout').strip())
    if not linker:
        raise ValueError('compiler linker is unavailable')

    # GCC's dry-run assembler outputs do not exist. None of these fixed
    # harness commands uses LTO; the plugin's scratch files also do not exist.
    inputs = []
    args = iter(collect_args)
    for arg in args:
        if arg in {'-plugin', '-o'}:
            if next(args, None) is None:
                raise ValueError('incomplete linker argument')
        elif arg.startswith('-plugin-opt='):
            continue
        elif re.fullmatch(r'cc[A-Za-z0-9]+\.o', Path(arg).name) and not Path(arg).exists():
            continue
        else:
            inputs.append(arg)
    with tempfile.TemporaryDirectory(prefix='efs-harness-link-') as scratch:
        trace = compiler_probe([linker, '--trace', '--unresolved-symbols=ignore-all',
                                *inputs, '-o', str(Path(scratch) / 'probe')], 'stdout')
    paths = [Path(line) for line in trace.splitlines()]
    if not paths or any(not p.is_absolute() or not p.is_file() for p in paths):
        raise ValueError('unrecognized linker trace')
    # A thin archive refers to members outside the archive. The harnesses'
    # system link inputs use regular archives; decline reuse otherwise.
    for path in paths:
        with path.open('rb') as f:
            if f.read(8) == b'!<thin>\n':
                raise ValueError('thin archive link input')
    return [linker, *paths]


def compiler_tools(command):
    """Identify the GNU driver, compiler, assembler, linker and link inputs."""
    trace = compiler_probe(command + ['-###'], 'stderr')
    paths = {shutil.which(command[0])}
    collect_args = None
    for line in trace.splitlines():
        if not line.startswith((' ', '\t')):
            continue
        args = shlex.split(line)
        if not args:
            continue
        tool = shutil.which(args[0])
        if tool:
            paths.add(tool)
        if Path(args[0]).name == 'collect2':
            collect_args = args[1:]
        paths.update(arg for arg in args[1:] if arg.startswith('/') and
                     Path(arg).is_file())
    if not collect_args:
        raise ValueError('unsupported linker selection')
    paths.update(str(p) for p in link_inputs(command, collect_args))
    return [tool_identity(p) for p in sorted(paths)]


def dependency_key(command, sources):
    deps = compiler_probe(command + ['-M', '-MT', 'efs-build'] + sources, 'stdout')
    # GCC/Clang emit make rules, with escaped spaces and doubled dollars.
    files = set(sources)
    for rule in deps.replace('\\\n', ' ').splitlines():
        target, sep, inputs = rule.partition(':')
        if target != 'efs-build' or not sep:
            raise ValueError('unrecognized compiler dependencies')
        # Quotes are literal in a make filename. Decode only GCC/Clang's
        # ordinary filename escapes and decline ambiguous backslash forms.
        for word in re.split(r'(?<!\\)[ \t]+', inputs.strip()):
            path = re.sub(r'\\([ \t#])', r'\1', word)
            if '\\' in path:
                raise ValueError('unsupported escaping in compiler dependencies')
            if path:
                files.add(path.replace('$$', '$'))
    if not deps:
        raise ValueError('compiler produced no dependencies')
    signatures = []
    for path in sorted(files):
        data = Path(path).read_bytes()
        if re.search(rb'\b__(?:DATE|TIME|TIMESTAMP)__\b', data):
            raise ValueError('time-dependent compiler input')
        signatures.append((path, digest(data)))
    return signatures


def cached_build(cache, path, source, command, linked):
    # Only the direct Linux GNU toolchain and fixed harness compile flags
    # are eligible. Arbitrary linker/search flags keep the ordinary build.
    if not sys.platform.startswith('linux') or any(os.environ.get(k) for k in (
            'GCC_EXEC_PREFIX', 'COMPILER_PATH', 'LIBRARY_PATH', 'GNUTARGET',
            'LDEMULATION', 'LD_RUN_PATH', 'LD_PRELOAD', 'LD_AUDIT')):
        raise ValueError('unsupported toolchain environment')
    cc = shutil.which(command[0])
    if cc is None or not re.fullmatch(r'(?:.+-)?(?:gcc|cc)(?:-[0-9.]+)?',
                                      Path(cc).resolve().name):
        raise ValueError('unsupported compiler driver')
    with open(cc, 'rb') as driver:
        if driver.read(4) != b'\x7fELF':
            raise ValueError('unsupported compiler driver')
    # These runtime variables differ per scenario and are irrelevant to the
    # supported direct compiler command. Include all other environment input.
    env = {k: v for k, v in os.environ.items() if k not in {
        'TMPDIR', 'TMP', 'TEMP', 'ASAN_OPTIONS', 'LSAN_OPTIONS',
        'TSAN_OPTIONS', 'UBSAN_OPTIONS', 'EFS_TEST_HARNESS_CACHE', '_',
    }}
    directory = cache.resolve() / identity((str(Path.cwd()), path.name,
                                            digest(source), command, linked, env))
    directory.mkdir(exist_ok=True)
    generated = directory / path.name
    with (directory / 'source.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not generated.exists() or generated.read_bytes() != source:
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
                out.write(source)
            os.replace(out.name, generated)
    sources = [str(generated), *linked]
    # Discovery reads the immutable generated source and can overlap across
    # callers. Serialize only build/publication of the same exact artifact.
    tools = compiler_tools(command + sources)
    dependencies = dependency_key(command, sources)
    key = identity((tools, dependencies))
    with (directory / (key + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        artifact = directory / key
        exe = artifact / path.stem
        checksum = artifact / 'sha256'
        if (checksum.is_file() and exe.is_file() and os.access(exe, os.X_OK)
                and checksum.read_text() == digest(exe.read_bytes())):
            return str(exe)

        with tempfile.TemporaryDirectory(dir=directory) as scratch:
            stage = Path(scratch) / 'build'
            stage.mkdir()
            pending = stage / path.stem
            subprocess.run(command + sources + ['-o', str(pending)], check=True)
            if (dependencies != dependency_key(command, sources) or
                    tools != compiler_tools(command + sources)):
                raise RuntimeError('generated harness inputs changed during compilation')
            (stage / 'sha256').write_text(digest(pending.read_bytes()))
            # Publish the executable, its checksum and compiler sidecars
            # together. A dead builder can leave a miss, never a partial hit.
            if artifact.exists():
                artifact.rename(Path(scratch) / 'invalid')
            stage.rename(artifact)
        return str(exe)


def build_harness(path, source, compiler, flags, linked=(), *, reuse=True):
    command = compiler + flags
    cache = os.environ.get('EFS_TEST_HARNESS_CACHE')
    supported = ('-std=', '-D', '-U', '-O', '-g', '-Wall', '-Wextra', '-Werror',
                 '-Wno-', '-pthread', '-I', '-fsanitize=', '-fno-omit-frame-pointer')
    # Paths consumed by -include are data, not flags. All remaining options
    # must be the harness compiler options above; no user link options.
    options = iter(flags)
    eligible = all(next(options, '').startswith('/') if arg == '-include'
                   else arg.startswith(supported) for arg in options)
    if cache and reuse and eligible and len(compiler) == 1:
        try:
            return cached_build(Path(cache), path, source.encode(), command, linked)
        except (OSError, ValueError):
            # Run the original build on unsupported inputs, corrupt cache
            # metadata or a compiler probe failure; retain its diagnostics.
            pass
    path.write_text(source)
    exe = str(path.with_suffix(''))
    subprocess.run(command + [str(path), *linked, '-o', exe], check=True)
    return exe
