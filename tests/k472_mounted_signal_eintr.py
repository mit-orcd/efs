#!/usr/bin/env python3
"""K472 mounted cell (BY HAND, not a make target): stat() or open() that waits for another mount must not return EINTR
because the program got an ordinary signal with a handler (SIGCHLD). POSIX lists no EINTR for stat(); open() may return it,
but on a local file system Linux does neither call, with or without SA_RESTART. Only a fatal signal ends such a call early.

Run (/usr/bin/python3 or a 3.9 host): EFS_STORE_ROOT=<run dir on /data1/NN> EFS_MOUNT_ROOT=/tmp/efs/mounts/<run>
  TMPDIR=/tmp/efs/mounts/<run> [K472_SECS=60] [K472_FILES=32] [K472_MIN=100] python3 tests/k472_mounted_signal_eintr.py

Cell: three members, mounts A (member 1) and B (member 2) on one host. A writer thread cycles over K472_FILES files in one
directory on A, and for each one opens, writes 4 KiB at offset 0 and closes it (so B's calls on a file A has just written
have to wait for A). The probe (a small C program compiled by this script) loops over the same files on B: stat(), then
open() + close(), forking one short child per iteration under a signal. Python is not used for the probe: Python repeats
calls after EINTR and would hide the defect.

Arms (each K472_SECS long):
  mount-sigrestart   B, SIGCHLD handler with SA_RESTART
  mount-sigplain     B, SIGCHLD handler without SA_RESTART
  mount-nosig        B, no signal, no fork (control: the same calls)
  local-sigplain     local files, SIGCHLD handler without SA_RESTART (comparison)
  local-nosig        local files, no signal (comparison)

Verdict per arm and per call (stat and open each), in the three mount arms:
  FAIL    any EINTR, or any other errno (the errno is named: first errno and count)
  NOTRUN  fewer than K472_MIN (default 100) calls over 10 ms: the calls did not wait enough to show anything
  PASS    otherwise
The cell is PASS only when all four signal-arm verdicts are PASS; one FAIL makes it FAIL; any NOTRUN makes it NOTRUN. The
writer's write() failing (an exception) or a mount arm with no write ends the cell as NOTRUN with the exception.
Local arms are comparison only: their verdicts print but do not gate.
A PASS of open() proves little for K472: a parked open() returns EINTR only rarely in this cell, so the unit case that
parks open() is the one that covers it (docs/status/k/K472.md).
"""
import atexit, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path

from k33_daemons import Cluster, Mount, fuse_ok

SECS = int(os.environ.get('K472_SECS', '60'))
NFILES = int(os.environ.get('K472_FILES', '32'))
MIN_WAITED = int(os.environ.get('K472_MIN', '100'))
WRITER_SLEEP = float(os.environ.get('K472_WSLEEP', '0.005'))
CC = os.environ.get('K472_CC', 'cc')
NOTRUN = 77

PROBE = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
static volatile sig_atomic_t chld;
static void on_chld(int s) { (void)s; chld++; }
static double now_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
struct tally { long calls, eintr, other, waited; int first_errno; double max_ms; };
static void note(struct tally *k, int failed, int err, double d) {
    k->calls++;
    if (failed && err == EINTR) k->eintr++;
    else if (failed) k->other++;
    if (failed && !k->first_errno) k->first_errno = err;
    if (d > 10.0) k->waited++;
    if (d > k->max_ms) k->max_ms = d;
}
int main(int argc, char **argv) {
    if (argc != 5) { fprintf(stderr, "usage: k472probe PREFIX COUNT SECS none|restart|plain\n"); return 2; }
    const char *prefix = argv[1], *mode = argv[4];
    long count = atol(argv[2]);
    double secs = atof(argv[3]);
    int sig = strcmp(mode, "none") != 0;
    if (sig) {
        struct sigaction sa; memset(&sa, 0, sizeof sa);
        sa.sa_handler = on_chld; sigemptyset(&sa.sa_mask);
        sa.sa_flags = strcmp(mode, "restart") == 0 ? SA_RESTART : 0;
        if (sigaction(SIGCHLD, &sa, NULL)) { perror("sigaction"); return 2; }
    }
    struct tally st = {0}, op = {0};
    long forks = 0, i = 0;
    char path[4096];
    double end = now_ms() + secs * 1000;
    while (now_ms() < end) {
        if (sig) {
            pid_t p = fork();
            if (p == 0) _exit(0);
            if (p > 0) forks++;
        }
        snprintf(path, sizeof path, "%s%ld", prefix, i % count);
        i++;
        struct stat sb; double t = now_ms();
        int r = stat(path, &sb);
        note(&st, r != 0, r ? errno : 0, now_ms() - t);
        t = now_ms();
        int fd = open(path, O_RDONLY);
        int oerr = fd < 0 ? errno : 0;
        if (fd >= 0) close(fd);
        note(&op, fd < 0, oerr, now_ms() - t);
        if (sig) while (waitpid(-1, NULL, WNOHANG) > 0) { }
    }
    printf("RESULT mode=%s forks=%ld sigchld=%d "
           "stat_calls=%ld stat_eintr=%ld stat_other_err=%ld stat_first_errno=%d stat_waited=%ld stat_max_ms=%.1f "
           "open_calls=%ld open_eintr=%ld open_other_err=%ld open_first_errno=%d open_waited=%ld open_max_ms=%.1f\n",
           mode, forks, (int)chld,
           st.calls, st.eintr, st.other, st.first_errno, st.waited, st.max_ms,
           op.calls, op.eintr, op.other, op.first_errno, op.waited, op.max_ms);
    return 0;
}
'''


def build_probe(work):
    src, exe = work / 'k472probe.c', work / 'k472probe'
    src.write_text(PROBE)
    r = subprocess.run([CC, '-O2', '-Wall', '-Wextra', '-Werror', '-o', str(exe), str(src)], capture_output=True, text=True)
    assert r.returncode == 0, 'probe build failed:\n' + r.stderr
    return exe


RESULT = re.compile(r'^RESULT (.*)$', re.M)


def run_probe(exe, prefix, mode):
    r = subprocess.run([str(exe), str(prefix), str(NFILES), str(SECS), mode], capture_output=True, text=True,
                       timeout=SECS * 3 + 120)
    m = RESULT.search(r.stdout)
    assert r.returncode == 0 and m, f'probe {mode} on {prefix}: rc={r.returncode}\n{r.stdout}{r.stderr}'
    return dict(kv.split('=', 1) for kv in m.group(1).split())


def verdict(r, kind):
    """One call type in one arm: FAIL on EINTR or another errno, NOTRUN under K472_MIN waited calls, PASS otherwise."""
    calls, waited = r[kind + '_calls'], int(r[kind + '_waited'])
    eintr, other, first = int(r[kind + '_eintr']), int(r[kind + '_other_err']), int(r[kind + '_first_errno'])
    head = f'waited {waited} of {calls} calls'
    if eintr:
        return 'FAIL', f'EINTR {eintr} of {calls} calls; {head}'
    if other:
        return 'FAIL', f'errno {first} ({os.strerror(first)}) {other} times of {calls} calls; {head}'
    if waited < MIN_WAITED:
        return 'NOTRUN', f'{head}: fewer than {MIN_WAITED} waited calls'
    return 'PASS', f'{head}, 0 EINTR'


def main():
    if not fuse_ok():
        print('K472 mounted signal EINTR: NOTRUN (FUSE unavailable)')
        return NOTRUN
    work = Path(tempfile.mkdtemp(prefix='efs-k472-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    c = Cluster(work, 'k472', [1, 2, 3], env)
    atexit.register(lambda: c.stop_all())
    exe = build_probe(work)
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    a = Mount(c, 1, 'mntA')
    b = Mount(c, 2, 'mntB')
    dname = 'k472d'
    (a.path / dname).mkdir()
    fa = [a.path / dname / f'f{i}' for i in range(NFILES)]
    for p in fa:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT, 0o644)
        os.pwrite(fd, b'w' * 4096, 0)
        os.close(fd)
    stop = threading.Event()
    writes = {'n': 0}
    writer_exc = []
    wfds = [os.open(p, os.O_WRONLY | os.O_APPEND) for p in fa]  # A holds every file open and keeps appending to it

    def writer():  # B's calls on a file A holds open and is appending to wait for A (the size and mtime move)
        try:
            while not stop.is_set():
                for fd in wfds:
                    if stop.is_set():
                        break
                    os.write(fd, b'w' * 4096)
                    writes['n'] += 1
                    time.sleep(WRITER_SLEEP)
        except BaseException as e:  # kept: the cell ends NOTRUN with it
            writer_exc.append(repr(e))

    th = threading.Thread(target=writer, daemon=True)
    th.start()
    local = Path(tempfile.mkdtemp(prefix='k472-local-', dir=os.environ.get('TMPDIR')))
    for i in range(NFILES):
        (local / f'f{i}').write_bytes(b'l' * 4096)
    mprefix = str(b.path / dname / 'f')
    lprefix = str(local / 'f')
    arms = [('mount-sigrestart', mprefix, 'restart', True),
            ('mount-sigplain', mprefix, 'plain', True),
            ('mount-nosig', mprefix, 'none', True),
            ('local-sigplain', lprefix, 'plain', False),
            ('local-nosig', lprefix, 'none', False)]
    res, wr, notrun_why = {}, {}, []
    try:
        for label, prefix, mode, on_mount in arms:
            w0 = writes['n']
            r = run_probe(exe, prefix, mode)
            res[label] = r
            wr[label] = writes['n'] - w0
            if on_mount and (writer_exc or wr[label] == 0):
                notrun_why.append(f'writer on mount A: {wr[label]} writes in {label}'
                                  + (f', exception {writer_exc[0]}' if writer_exc else ''))
            print(f'K472 {label}: forks={r["forks"]} sigchld={r["sigchld"]} writer_writes={wr[label]} '
                  + ' '.join(f'{k}={v}' for k, v in r.items() if k not in ('mode', 'forks', 'sigchld')), flush=True)
            if notrun_why:
                break
    finally:
        stop.set()
        th.join(timeout=10)
        for fd in wfds:
            os.close(fd)
    print(f'K472 table (waited = calls over 10 ms; PASS needs at least {MIN_WAITED} waited calls per call type):')
    gate = {}
    for label, r in res.items():
        for kind in ('stat', 'open'):
            v, why = verdict(r, kind)
            print(f'  {label:17s} {kind:4s} {v:6s} {why}')
            if label in ('mount-sigrestart', 'mount-sigplain', 'mount-nosig'):
                gate[(label, kind)] = (v, why)
    print('  note: open() EINTR is rare in this cell (run 1: 1 in 4773 calls; run 2: 0 in 4792); a PASS of open() here does not '
          'prove the fix. The parked open() needs its own unit case (docs/status/k/K472.md).')
    ctl = res.get('mount-nosig')
    if ctl and (int(ctl['stat_eintr']) or int(ctl['open_eintr']) or int(ctl['stat_other_err']) or int(ctl['open_other_err'])):
        print('K472 mounted signal EINTR: FAIL (the control arm without signals returned errors: the harness is wrong)')
        return 1
    fails = [f'{l} {k}: {w}' for (l, k), (v, w) in gate.items() if v == 'FAIL' and l != 'mount-nosig']
    if fails:
        print('K472 mounted signal EINTR: FAIL (red: ' + '; '.join(fails) + ')')
        return 1
    sig_verdicts = [gate[(l, k)] for l in ('mount-sigrestart', 'mount-sigplain') for k in ('stat', 'open') if (l, k) in gate]
    if notrun_why or len(sig_verdicts) < 4 or any(v != 'PASS' for v, _ in sig_verdicts):
        why = notrun_why or [f'{l} {k}: {w}' for (l, k), (v, w) in gate.items() if v != 'PASS' and l != 'mount-nosig']
        print('K472 mounted signal EINTR: NOTRUN (' + '; '.join(why) + ')')
        return NOTRUN
    print('K472 mounted signal EINTR: PASS (all four signal-arm verdicts PASS: no EINTR or error from stat() or open() on mount B '
          'under SIGCHLD; the open() note above applies)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
