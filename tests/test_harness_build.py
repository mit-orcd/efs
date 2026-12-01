#!/usr/bin/env python3
"""Run-local generated harness builds preserve process runs and build inputs."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

import harness_build
from harness_build import build_harness

GNU = sys.platform.startswith('linux') and shutil.which('gcc')
CC = ['gcc' if GNU else 'cc']  # Independent of a wrapped suite compiler.
SOURCE = '''#include "outer.h"
#include <stdio.h>
int linked(void);
int main(int argc, char **argv) {
    if (argc != 2) return 1;
    printf("%s:%d:%d:%d\\n", argv[1], VALUE, EXTRA, linked());
    return 0;
}
'''


def check_cache(root):
    cache = root / 'builds'
    cache.mkdir()
    (root / 'outer.h').write_text('#include "inner.h"\n')
    header = root / 'inner.h'
    header.write_text('#define VALUE 1\n')
    linked = root / 'linked.c'
    linked.write_text('int linked(void) { return 2; }\n')
    flags = ['-I' + str(root), '-DEXTRA=3', '-g']
    init = {k: v for k, v in os.environ.items()
            if not k.startswith('EFS_TEST_') and k != 'EFS_LEAK_WRAP'}
    run = subprocess.run

    def build(case, *, source=SOURCE, compiler=CC, extra_flags=(), reuse=True):
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            exe = build_harness(Path(scratch) / 'test.c', source, compiler,
                                flags + list(extra_flags), [str(linked)], reuse=reuse)
            out = run([exe, case], check=True, capture_output=True, text=True).stdout.strip()
            return Path(exe), out

    with patch.dict(os.environ, init, clear=True), patch.object(
            harness_build.subprocess, 'run', wraps=run) as calls:
        os.environ['EFS_TEST_HARNESS_CACHE'] = str(cache)
        # Each caller supplies its own scratch directory and runs its own
        # child with different arguments. Concurrent starts share one build.
        with ThreadPoolExecutor(max_workers=3) as threads:
            results = list(threads.map(build, ('a', 'b', 'c')))
        first = results[0][0]
        assert [p for p, _ in results] == [first] * 3, results
        assert [out for _, out in results] == ['a:1:3:2', 'b:1:3:2', 'c:1:3:2']
        assert sum(cmd[:1] == CC and '-o' in cmd
                   for cmd, *_ in (call.args for call in calls.call_args_list)) == 1

        header.write_text('#define VALUE 4\n')
        new, out = build('header')
        assert new != first and out == 'header:4:3:2', (new, out)
        linked.write_text('int linked(void) { return 5; }\n')
        first, out = build('linked')
        assert new != first and out == 'linked:4:3:5', (first, out)

        new, out = build('flag', extra_flags=['-UEXTRA', '-DEXTRA=6'])
        assert new != first and out == 'flag:4:6:5', (new, out)
        new, out = build('source', source=SOURCE.replace('linked());', 'linked()+5);'))
        assert new != first and out == 'source:4:3:10', (new, out)

        # Simulate replacing a selected tool at the same path (the command
        # and version text can remain the same).
        tool_identity = harness_build.tool_identity
        with patch.object(harness_build, 'tool_identity',
                          side_effect=lambda p: (*tool_identity(p), 'replacement')):
            assert build('compiler')[0] != first

        with patch.dict(os.environ, EFS_TEST_TSAN='1'):
            # Instrumentation flags are checked independently above. The
            # mode itself also partitions artifacts even with identical argv.
            assert build('mode')[0] != first
        with patch.dict(os.environ, EFS_TEST_SANITIZE='1'):
            assert build('asan')[0] != first
        with patch.dict(os.environ, EFS_LEAK_WRAP='valgrind'):
            assert build('memcheck')[0] != first

        # Each override and opt-out takes the original non-cache path.
        assert cache not in build('override', reuse=False)[0].parents
        assert cache not in build('wrapper', compiler=['env', *CC])[0].parents
        with patch.dict(os.environ, EFS_TEST_HARNESS_CACHE=''):
            assert cache not in build('opt-out')[0].parents

        first.write_bytes(b'corrupt artifact')
        assert build('repair') == (first, 'repair:4:3:5')
        (first.parent / 'sha256').unlink()
        assert build('incomplete') == (first, 'incomplete:4:3:5')


def check_link_and_make_syntax(root):
    cache = root / 'cache'
    cache.mkdir()

    def run(source, flags, expected):
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            exe = build_harness(Path(scratch) / 'test.c', source, CC, flags)
            assert subprocess.run([exe]).returncode == expected
            return Path(exe)

    with patch.dict(os.environ, EFS_TEST_HARNESS_CACHE=str(cache)):
        # A custom -L/-l resolution cannot silently reuse an old archive.
        impl = root / 'impl.c'
        obj = root / 'impl.o'
        archive = root / 'libfixture.a'
        source = 'int impl(void); int main(void) { return impl(); }'
        # GNU ld visits archives left to right. The helper puts flags
        # before the generated TU, so seed the symbol before -lfixture.
        flags = ['-Wl,-u,impl'] if sys.platform.startswith('linux') else []
        flags += ['-L' + str(root), '-lfixture']
        for expected in (1, 2):
            impl.write_text(f'int impl(void) {{ return {expected}; }}\n')
            subprocess.run(CC + ['-c', str(impl), '-o', str(obj)], check=True)
            subprocess.run(['ar', 'rcs', str(archive), str(obj)], check=True)
            exe = run(source, flags, expected)
            assert cache not in exe.parents

        # -M does not quote these Make filenames as shell words. A decoy
        # without the literal double quotes must not stand in for the input.
        header = root / 'inner"quoted".h'
        (root / 'innerquoted.h').write_text('#define CHOSEN 99\n')
        source = '#include <inner"quoted".h>\nint main(void) { return CHOSEN; }'
        for expected in (3, 4):
            header.write_text(f'#define CHOSEN {expected}\n')
            run(source, ['-I' + str(root)], expected)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='efs-harness-regression-') as tmp:
        root = Path(tmp).resolve()
        if GNU:
            check_cache(root)
        check_link_and_make_syntax(root)
    print('generated harness build: separate processes, invalidation, syntax and repair PASS')
