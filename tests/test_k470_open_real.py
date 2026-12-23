#!/usr/bin/env python3
"""K470 unit (no cluster, no host): a plain open() of an existing name runs the REAL client code.

Sliced from the source (not modelled): efs_open_acquire_fileid_mode (open.c, the 30 s admission loop),
efs_open_acquire_fileid, efs_open_acquire, open_gone_errno (open.c) and fuse_stat_errno (support.c).
Stubbed: only the layer below, efs_open_acquire_fileid_run (one attempt answers BUSY or OK), the clock and
the deadline helpers.

Cases (the invariant on K470: open() waits inside its bound and succeeds, or returns EIO with one log line,
never EBUSY):
  A  BUSY for a while, then OK: open() succeeds (rc 0).
  B  BUSY to the bound: must be EIO with one log line. Red on devel: the loop ends at 30 s and
     fuse_stat_errno maps the last BUSY to EBUSY (support.c), with no line.

Usage: test_k470_open_real.py [REPO_ROOT]   (default: this checkout). Python 3.9 compatible.
"""
from pathlib import Path
import errno as E, os, re, subprocess, sys, tempfile

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
op = (root / 'src/client/efs_fuse/open.c').read_text()
sup = (root / 'src/client/efs_fuse/support.c').read_text()


def function(text, name, ret='int'):
    m = re.search(r'^(?:static )?' + ret + ' ' + name + r'\([^)]*\)\n\{', text, re.M)
    if not m:
        raise RuntimeError('not found: ' + name)
    return text[m.start():text.index('\n}', m.end()) + 2]


# the 30 s bound of the admission loop, read from source so a change shows here
assert 'uint64_t deadline=stats_now_ms()+30000;' in function(op, 'efs_open_acquire_fileid_mode')

code = r'''
#include "efs/common.h"
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
typedef uint64_t efs_ino_t;

/* ---- stubs: the clock, the deadline helpers, and the one layer below the loop ---- */
static uint64_t clock_ms, deadline_ms;
static int busy_passes, calls;
uint64_t stats_now_ms(void) { return clock_ms; }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline_ms; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline_ms = d; }
int efs_client_rpc_past_deadline(void) { return deadline_ms && clock_ms >= deadline_ms; }
void efs_client_opid_wait(unsigned max_ms) { clock_ms += max_ms; }
/* one attempt of the admission: 1 ms of clock per attempt; BUSY with admission_busy while busy_passes lasts */
static int efs_open_acquire_fileid_run(efs_ino_t ino, uint64_t gen, uint64_t token, int *handed_off,
                                       int *admission_busy)
{
    (void)ino; (void)gen; (void)token; (void)handed_off;
    *admission_busy = 0;
    clock_ms += 1;
    calls++;
    if (busy_passes < 0 || calls <= busy_passes) {
        *admission_busy = 1;
        return EFS_ERR_BUSY;
    }
    return EFS_OK;
}

/* ---- sliced from the source ---- */
int fuse_stat_errno(int rc);
''' + '\n'.join([
    function(op, 'efs_open_acquire_fileid_mode'),
    function(op, 'efs_open_acquire_fileid'),
    function(op, 'efs_open_acquire'),
    function(op, 'open_gone_errno'),
    function(sup, 'fuse_stat_errno'),
]) + r'''

static const char *en(int rc) {
    switch (-rc) { case 0: return "OK"; case EIO: return "EIO"; case EBUSY: return "EBUSY"; default: return "other"; }
}

int main(int argc, char **argv) {
    busy_passes = atoi(argv[1]);      /* BUSY answers before OK; -1: BUSY always */
    clock_ms = 0; deadline_ms = 0; calls = 0;
    /* the tail of efs_fuse_open_ino_run for an existing regular file: efs_open_acquire, then open_gone_errno */
    int hrc = efs_open_acquire(42);
    int r = hrc == EFS_OK ? 0 : open_gone_errno(hrc, 42);
    printf("RESULT open=%d (%s) clock_ms=%llu calls=%d\n", r, en(r),
           (unsigned long long)clock_ms, calls);
    return 0;
}
'''


def run_case(exe, busy_passes):
    out = subprocess.run([str(exe), str(busy_passes)], capture_output=True, text=True)
    line = [l for l in out.stdout.splitlines() if l.startswith('RESULT')]
    return (line[0] if line else out.stdout), out.stderr.strip()


def main():
    with tempfile.TemporaryDirectory(prefix='k470-open-') as d:
        src = Path(d) / 'open_real.c'
        src.write_text(code)
        exe = Path(d) / 'open_real'
        cc = os.environ.get('CC', 'cc')
        subprocess.run([cc, '-std=gnu11', '-Wall', '-Wno-unused-function', '-include', 'sys/stat.h',
                        '-include', 'fcntl.h', '-include', 'sys/types.h',
                        '-I', str(root / 'include'), '-I', str(root / 'src/common'),
                        '-I', str(root / 'src/client/efs_fuse'), '-I', str(root / 'src/client'),
                        '-o', str(exe), str(src)], check=True)
        failures = 0

        print('case A: BUSY for 5 attempts, then OK: open() must succeed')
        line, log = run_case(exe, 5)
        print(f'  {line}; stderr lines: {len(log.splitlines()) if log else 0}')
        if 'open=0 (OK)' not in line:
            print('  FAIL: open() did not succeed after the server answered OK')
            failures += 1

        print('case B: BUSY to the bound (30 s): open() must return EIO with one log line, never EBUSY')
        line, log = run_case(exe, -1)
        n_lines = len(log.splitlines()) if log else 0
        print(f'  {line}; stderr lines: {n_lines}' + (f' -> {log}' if log else ''))
        if 'EBUSY' in line:
            print('  FAIL: open() returned EBUSY at its bound (fuse_stat_errno maps BUSY to EBUSY)')
            failures += 1
        elif 'open=-5 (EIO)' not in line or n_lines != 1:
            print('  FAIL: expected EIO and exactly one log line at the bound')
            failures += 1

        print('k470 plain open at its bound: ' + ('FAIL' if failures else 'PASS'))
        return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
