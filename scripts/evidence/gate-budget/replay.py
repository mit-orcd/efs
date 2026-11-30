#!/usr/bin/env python3
"""Time unit commands alone and beside the gate's tail cohort, in a built tree.

  replay.py --cmds FILE --target CMD... --mode alone|cohort|cpu|fsync|stream|files [--reps N] [--jobs 8]

FILE holds one command per line in the runner's start order (timings.py --cohort).
cohort: all of FILE through a pool of --jobs, as the runner does. alone: only the
targets, one at a time. The others run only the targets beside --loaders processes
(default jobs-1): cpu busy loops, fsync 4 KiB write+fsync, stream 1 MiB write+fsync
cycling over 256 MiB, files create+write 64 KiB+fsync+rename+unlink. --wrap prefixes each target (strace). Prints one TSV
line per target run: mode rep wall user sys blocked rc command, where blocked is
wall minus CPU seconds (meaningful for single-threaded targets only).
"""
import argparse, os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

LOAD = {
    'cpu': 'while True: pass',
    'fsync': 'import os,sys\nfd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT,0o600)\n'
             'while True:\n os.pwrite(fd,bytes(4096),0); os.fsync(fd)',
    'stream': 'import os,sys\nfd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT,0o600); b=os.urandom(1<<20); i=0\n'
              'while True:\n os.pwrite(fd,b,(i%256)<<20); os.fsync(fd); i+=1',
    'files': 'import os,sys\nd=sys.argv[1]; os.mkdir(d); b=os.urandom(65536); i=0\n'
             'while True:\n p=os.path.join(d,str(i)); fd=os.open(p,os.O_WRONLY|os.O_CREAT,0o600); os.write(fd,b); os.fsync(fd); os.close(fd)\n'
             ' os.rename(p,p+".r"); os.unlink(p+".r"); i+=1',
}


def run(cmd, base):
    tmp = tempfile.mkdtemp(prefix='case-', dir=base)
    t = time.monotonic()
    p = subprocess.Popen(['bash', '-c', cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=dict(os.environ, TMPDIR=tmp))
    _, status, ru = os.wait4(p.pid, 0)
    p.returncode = status
    wall = time.monotonic() - t
    shutil.rmtree(tmp, ignore_errors=True)
    return wall, ru.ru_utime, ru.ru_stime, os.waitstatus_to_exitcode(status) if hasattr(os, 'waitstatus_to_exitcode') else status >> 8


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--cmds', required=True)
    a.add_argument('--target', action='append', required=True, help='exact command line')
    a.add_argument('--mode', required=True, choices=['alone', 'cohort'] + list(LOAD))
    a.add_argument('--reps', type=int, default=10)
    a.add_argument('--jobs', type=int, default=8)
    a.add_argument('--loaders', type=int, help='load processes (default jobs-1)')
    a.add_argument('--wrap', default='', help='prefix of each target command; {rep} and {n} are filled in')
    o = a.parse_args()
    cmds = [l for l in open(o.cmds).read().split('\n') if l]
    missing = [t for t in o.target if t not in cmds]
    assert not missing, 'targets not in %s: %s' % (o.cmds, missing)
    base = os.environ.get('TMPDIR') or '.'
    for rep in range(o.reps):
        def one(cmd):
            full = cmd
            if cmd in o.target and o.wrap:
                env, words = [], cmd.split(' ')
                while '=' in words[0]:
                    env.append(words.pop(0))
                full = ' '.join(env + [o.wrap.format(rep=rep, n=o.target.index(cmd))] + words)
            wall, u, s, rc = run(full, base)
            if cmd in o.target:
                print('%s\t%d\t%.2f\t%.2f\t%.2f\t%.2f\t%d\t%s' % (o.mode, rep, wall, u, s, wall - u - s, rc, cmd), flush=True)
            elif rc:
                print('# cohort command failed rc=%d: %s' % (rc, cmd), file=sys.stderr)
        load = []
        if o.mode in LOAD:
            d = tempfile.mkdtemp(prefix='load-', dir=base)
            load = [subprocess.Popen([sys.executable, '-c', LOAD[o.mode], os.path.join(d, str(i))]) for i in range(o.loaders or o.jobs - 1)]
            time.sleep(0.5)  # measurement tool only: the load is running before the target starts
        try:
            if o.mode == 'cohort':
                with ThreadPoolExecutor(o.jobs) as pool:
                    list(pool.map(one, cmds))
            else:
                for t in o.target:
                    one(t)
        finally:
            for p in load:
                p.kill()
                p.wait()
            if load:
                shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':
    main()
