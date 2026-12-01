#!/usr/bin/env python3
"""K182: save_desired() (src/server/raft_host.c), cut from the source and run under ASan, UBSan and LSan.

Success writes the four bytes and leaves no .tmp; a failed allocation, open(), write(), fsync() or rename() returns the
error, leaves the old file as it was and no .tmp, and leaks nothing. Two mutants of the function (no unlink() after a
failed write or rename, no free()) must be refused. A short write() is not covered. Linux (needs /dev/full, /dev/null).
Not part of make test. Run from anywhere: python3 scripts/evidence/k182/save_desired_check.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

src = (Path(__file__).resolve().parents[3] / 'src/server/raft_host.c').read_text()


def cut(head):
    a = src.index(head)
    return src[a:src.index('\n}\n', a) + 3]


code = r'''
#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define EFS_MAX_PATH 4096
#define EFS_OK 0
#define EFS_ERR_IO (-1)
#define EFS_ERR_NOMEM (-2)
struct efs_raft_host { char mdraft[EFS_MAX_PATH]; };
static void wr32be(uint8_t *p, uint32_t v) { p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v; }
static int fail_alloc;
static void *test_malloc(size_t n) { return fail_alloc ? NULL : malloc(n); }
#define malloc test_malloc
''' + cut('static void desired_path(') + cut('static int save_desired(') + r'''
static uint32_t read_file(const char *p)
{
    uint8_t b[4];
    int fd = open(p, O_RDONLY);
    assert(fd >= 0 && read(fd, b, 4) == 4);
    close(fd);
    return (uint32_t)b[0] << 24 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 8 | b[3];
}

int main(int argc, char **argv)
{
    struct efs_raft_host h;
    struct stat st;
    char path[8192], tmp[8192];
    assert(argc == 2);
    snprintf(h.mdraft, sizeof(h.mdraft), "%s", argv[1]);
    snprintf(path, sizeof(path), "%s/desired.1", argv[1]);
    snprintf(tmp, sizeof(tmp), "%s/desired.1.tmp", argv[1]);

    assert(save_desired(&h, 1, 0x01020304u) == EFS_OK);
    assert(read_file(path) == 0x01020304u && lstat(tmp, &st) != 0);

    fail_alloc = 1;
    assert(save_desired(&h, 1, 7) == EFS_ERR_NOMEM);
    fail_alloc = 0;
    assert(read_file(path) == 0x01020304u && lstat(tmp, &st) != 0);

    assert(mkdir(tmp, 0755) == 0); /* open() fails: EISDIR */
    assert(save_desired(&h, 1, 7) == EFS_ERR_IO && read_file(path) == 0x01020304u);
    assert(rmdir(tmp) == 0);

    assert(symlink("/dev/full", tmp) == 0); /* write() fails: ENOSPC */
    assert(save_desired(&h, 1, 7) == EFS_ERR_IO);
    assert(read_file(path) == 0x01020304u && lstat(tmp, &st) != 0);

    assert(symlink("/dev/null", tmp) == 0); /* write() takes the four bytes, fsync() fails: EINVAL */
    assert(save_desired(&h, 1, 7) == EFS_ERR_IO);
    assert(read_file(path) == 0x01020304u && lstat(tmp, &st) != 0);

    assert(unlink(path) == 0 && mkdir(path, 0755) == 0); /* rename() fails: the target is a directory */
    assert(save_desired(&h, 1, 7) == EFS_ERR_IO && lstat(tmp, &st) != 0);
    assert(rmdir(path) == 0);

    snprintf(h.mdraft, sizeof(h.mdraft), "%s/absent", argv[1]);
    assert(save_desired(&h, 1, 7) == EFS_ERR_IO);
    puts("save_desired: success and allocation, open, write, fsync, rename and missing-directory failures PASS");
    return 0;
}
'''

def build_run(text):
    with tempfile.TemporaryDirectory(prefix='efs-k182-') as d:
        c, exe, md = Path(d) / 'h.c', Path(d) / 'h', Path(d) / 'mdraft'
        md.mkdir()
        c.write_text(text)
        cc = os.environ.get('CC', 'gcc')
        subprocess.run([cc, '-std=c99', '-D_GNU_SOURCE', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', str(c), '-o', str(exe)], check=True)
        return subprocess.run([str(exe), str(md)], env=dict(os.environ, ASAN_OPTIONS='detect_leaks=1'),
                              capture_output=True, text=True)


base = build_run(code)
sys.stdout.write(base.stdout)
sys.stderr.write(base.stderr)
if base.returncode:
    sys.exit(base.returncode)
MUTANTS = [('no unlink() after a failed write or rename', '        else\n            unlink(tmp);\n', '        else\n            (void)0;\n'),
           ('no free()', '    free(tmp);\n    return rc;', '    return rc;')]
body = cut('static int save_desired(')
for name, old, new in MUTANTS:
    assert body.count(old) == 1, name
    r = build_run(code.replace(body, body.replace(old, new)))
    print('mutant %s: %s' % (name, 'refused' if r.returncode else 'SURVIVED'))
    if not r.returncode:
        sys.exit(1)
print('save_desired mutants: %d of %d refused PASS' % (len(MUTANTS), len(MUTANTS)))
