#!/usr/bin/env python3
"""K663: the Raft log's open. (3) A read error during replay names errno and the offset. (4) A failed fstat() of
raft.log is not taken for a new log: the open is refused and the log is left as it was.
A preloaded shim fails one call; no power cut. Linux only (LD_PRELOAD)."""
from sanitize_env import libefs
from pathlib import Path
import hashlib, os, struct, subprocess, sys, tempfile, zlib
if sys.platform != 'linux':
    print('K663: LD_PRELOAD fault injection requires Linux: NOTRUN'); raise SystemExit(77)
root = Path(__file__).resolve().parents[1]
driver = r'''
#include <efs/raft_disk.h>
#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) {
    (void)argc;
    struct efs_raft_disk *d = efs_raft_disk_open(argv[1], EFS_RAFT_DISK_SYNC);
    printf("open %s\n", d ? "ok" : "refused");
    if (d) efs_raft_disk_close(d);
    return 0;
}
'''
fault = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
static int is_log(int fd) {
    char path[64], target[512];
    snprintf(path, sizeof(path), "/proc/self/fd/%d", fd);
    ssize_t len = readlink(path, target, sizeof(target) - 1);
    if (len <= 0) return 0;
    target[len] = 0;
    return strstr(target, "/raft.log") != NULL;
}
static unsigned reads, stats;
__attribute__((destructor)) static void report(void) {
    fprintf(stderr, "k663 shim: raft.log preads=%u fstats=%u\n", reads, stats);
}
ssize_t pread(int fd, void *buf, size_t n, off_t off) {
    const char *fail = getenv("EFS_TEST_K663_PREAD");
    if (fail && is_log(fd) && ++reads == (unsigned)strtoul(fail, NULL, 10)) { errno = EIO; return -1; }
    ssize_t (*real)(int, void *, size_t, off_t) = dlsym(RTLD_NEXT, "pread");
    return real(fd, buf, n, off);
}
int fstat(int fd, struct stat *st) {
    if (is_log(fd)) stats++;
    if (getenv("EFS_TEST_K663_FSTAT") && is_log(fd)) { errno = EIO; return -1; }
    int (*real)(int, struct stat *) = dlsym(RTLD_NEXT, "fstat");
    return real(fd, st);
}
'''
blob = bytearray(struct.pack('>II', 0x52464c31, 1))
for i in range(1, 65):
    body = struct.pack('>BIQQI', 2, 0, i, 7, 100) + bytes([i]) * 100
    blob.extend(struct.pack('>II', zlib.crc32(body), len(body)) + body)
bad = []
with tempfile.TemporaryDirectory(prefix='efs-k663-') as td:
    p = Path(td)
    (p / 'test.c').write_text(driver)
    (p / 'fault.c').write_text(fault)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-I' + str(root / 'include'), str(p / 'test.c'), libefs(),
                    '-pthread', '-lm', '-ldl', '-o', str(p / 'test')], check=True)
    subprocess.run(['cc', '-shared', '-fPIC', '-Wall', '-Wextra', str(p / 'fault.c'), '-ldl', '-o', str(p / 'fault.so')],
                   check=True)
    for label, extra in [('pread', {'EFS_TEST_K663_PREAD': '1'}), ('fstat', {'EFS_TEST_K663_FSTAT': '1'})]:
        folder = p / label
        folder.mkdir()
        log = folder / 'raft.log'
        log.write_bytes(blob)
        before = hashlib.sha256(blob).digest()
        r = subprocess.run([str(p / 'test'), str(folder)], env=dict(os.environ, LD_PRELOAD=str(p / 'fault.so'), **extra),
                           text=True, capture_output=True)
        opened = 'open ok' in r.stdout
        same = hashlib.sha256(log.read_bytes()).digest() == before
        lines = [l for l in r.stderr.splitlines() if 'raft' in l and 'k663 shim' not in l]
        print('K663 %s shim: %s' % (label, ' | '.join(l for l in r.stderr.splitlines() if 'k663 shim' in l) or '(not loaded)'))
        print('K663 %s: %s, log %s, size %d; stderr: %s' % (label, r.stdout.strip(), 'unchanged' if same else 'CHANGED',
                                                         log.stat().st_size, ' | '.join(lines) or '(none)'))
        if opened:
            bad.append('%s: the open succeeded' % label)
        if not same:
            bad.append('%s: the log changed' % label)
        if label == 'pread' and not any('errno' in l and 'offset' in l for l in lines):
            bad.append('pread: the read error names neither errno nor offset')
        if label == 'fstat' and not any('fstat' in l for l in lines):
            bad.append('fstat: the refusal does not name fstat')
for b in bad:
    print('K663 FAIL:', b)
print('K663 PASS' if not bad else 'K663 RED: %d failures' % len(bad))
sys.exit(1 if bad else 0)
