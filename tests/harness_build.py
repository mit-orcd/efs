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


def compiler_tools(command):
    """Identify the driver and the tools and explicit link inputs it selects."""
    trace = compiler_probe(command + ['-###'], 'stderr')
    paths = {shutil.which(command[0])}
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
            # GCC's collect2 dispatches the linker rather than printing it.
            linker = shutil.which('ld')
            if linker:
                paths.add(linker)
        paths.update(arg for arg in args[1:] if arg.startswith('/') and
                     Path(arg).is_file())
    if len(paths) == 1:
        raise ValueError('unrecognized compiler trace')
    return [tool_identity(p) for p in sorted(paths)]


def dependency_key(command, sources):
    deps = compiler_probe(command + ['-M', '-MT', 'efs-build'] + sources, 'stdout')
    # GCC/Clang emit make rules, with escaped spaces and doubled dollars.
    files = set(sources)
    for rule in deps.replace('\\\n', ' ').splitlines():
        target, sep, inputs = rule.partition(':')
        if target != 'efs-build' or not sep:
            raise ValueError('unrecognized compiler dependencies')
        files.update(path.replace('$$', '$') for path in shlex.split(inputs))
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
    # Support direct compiler drivers. Shell wrappers or multiword commands
    # can select another compiler or change input flags arbitrarily.
    cc = shutil.which(command[0])
    if cc is None:
        raise ValueError('compiler unavailable')
    with open(cc, 'rb') as driver:
        if driver.read(4) not in (b'\x7fELF', b'\xcf\xfa\xed\xfe',
                                  b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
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
    if cache and reuse and len(compiler) == 1:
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
