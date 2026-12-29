#!/usr/bin/env python3
"""K614: a second SIGTERM (or SIGHUP) while efs-fuse finishes after its unmount.

A mounted efs-fuse runs under gdb, stopped at the entry of efs_fuse_destroy(): the .destroy hook that
fuse_session_destroy() calls after the loop has ended and, on v1.0.2-alpha, after fuse_remove_signal_handlers().
There the test sends a second SIGTERM (or SIGHUP) and lets the process go on. Expected, as on a local file system:
the process is not ended by the signal; it flushes, settles and revokes its session ("session revoked at unmount"
with rc=0) and exits with the status a SIGTERM stop gives (15, libfuse's se->error). On v1.0.2-alpha the second
signal takes its default action and ends the process before the revoke.

usage: test_k614_second_signal.py [TERM|HUP]      Skipped (77, NOTRUN) without FUSE or gdb.
"""
import os, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k


def fuse_type(path):
    out = subprocess.run(['findmnt', '-n', '-o', 'FSTYPE', '--mountpoint', str(path)], capture_output=True, text=True)
    return out.stdout.strip()


def wait_for(cond, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def main():
    second = signal.SIGHUP if len(sys.argv) > 1 and sys.argv[1] == 'HUP' else signal.SIGTERM
    if os.getuid() == 0 or not k.fuse_ok():
        print('K614: NOTRUN (needs FUSE as non-root)')
        return 77
    if not shutil.which('gdb'):
        print('K614: NOTRUN (needs gdb)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k614-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    verdict, detail = 'NOTRUN', ''
    m = None
    gdb = None
    logp = work / 'k614.log'
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='256M')
        c.wait_members((1, 2, 3), 3, timeout=120)
        mnt = c.mnt / 'k614'
        mnt.mkdir(parents=True)
        cmdf = work / 'gdb.cmd'
        outf = work / 'gdb.out'
        gdb = subprocess.Popen(['gdb', '-q', '-nx', '-batch', '-ex', 'set pagination off', '-ex', 'set confirm off',
                                '--args', str(k.FUSE), c.ep(1), str(mnt), '-f', '-ofsname=none,subtype=efs-fuse'],
                               stdin=subprocess.PIPE, stdout=open(outf, 'w'), stderr=subprocess.STDOUT,
                               env=dict(env, EFS_FUSE_LOG=str(logp)))
        # efs-fuse logs to stderr; keep it in a file of its own through the shell-free route: gdb shares stdout.
        log = open(logp, 'w')
        gdb.stdin.write(b'handle SIGTERM SIGHUP SIGINT nostop pass noprint\n'
                        b'break efs_fuse_destroy\n'
                        b'run 2> ' + str(logp).encode() + b'\n'
                        b'printf "K614-STOPPED\\n"\n'
                        b'shell while [ ! -e ' + str(cmdf).encode() + b' ]; do sleep 0.1; done\n'
                        b'continue\n'
                        b'printf "K614-EXITED\\n"\n')
        gdb.stdin.flush()
        assert wait_for(lambda: mnt.exists() and fuse_type(mnt).startswith('fuse.efs'), 40), \
            f'{mnt}: findmnt does not show fuse.efs*: {outf.read_text()[-1500:]}'
        (mnt / 'f').write_bytes(b'k614' * 1024)
        assert (mnt / 'f').read_bytes() == b'k614' * 1024
        pid = None
        for p in Path('/proc').iterdir():
            if p.name.isdigit():
                try:
                    cmd = (p / 'cmdline').read_bytes().split(b'\0')
                except OSError:
                    continue
                if cmd and Path(cmd[0].decode(errors='replace')).name == 'efs-fuse' and str(mnt).encode() in cmd:
                    pid = int(p.name)
        assert pid, 'efs-fuse pid not found'
        os.kill(pid, signal.SIGTERM)
        if not wait_for(lambda: 'K614-STOPPED' in outf.read_text(), 90):
            detail = 'efs_fuse_destroy was not reached'
            return report(verdict, detail, logp, outf)
        os.kill(pid, second)
        time.sleep(0.5)
        cmdf.write_text('go')
        gdb.wait(timeout=180)
        wait_for(lambda: 'session revoked' in logp.read_text(errors='replace') or True, 0)
        text = logp.read_text(errors='replace')
        gout = outf.read_text(errors='replace')
        revoked_ok = 'session revoked at unmount' in text and 'session end gave up' not in text
        killed = 'Program terminated with signal' in gout.split('K614-STOPPED')[-1]
        name = signal.Signals(second).name
        tail = gout.split('K614-STOPPED')[-1]
        detail = (f'second {name} at efs_fuse_destroy: {"ended by a signal" if killed else "not ended by a signal"}, '
                  f'session revoked rc=0 {"seen" if revoked_ok else "absent"}; gdb: '
                  + ' | '.join(x.strip() for x in tail.strip().splitlines() if x.strip())[:300])
        if killed and not revoked_ok:
            verdict = 'RED'
        elif not killed and revoked_ok:
            verdict = 'GREEN'
        else:
            verdict = 'OTHER'
        return report(verdict, detail, logp, outf)
    finally:
        if gdb is not None and gdb.poll() is None:
            cmdf.write_text('go')
            try:
                gdb.wait(timeout=60)
            except subprocess.TimeoutExpired:
                gdb.kill()
        if mnt_left(c):
            subprocess.run([k.tool('fusermount3'), '-u', str(c.mnt / 'k614')], capture_output=True)
        c.stop_all()
        print('work', work, flush=True)


def mnt_left(c):
    p = c.mnt / 'k614'
    return p.exists() and fuse_type(p).startswith('fuse')


def report(verdict, detail, logp, outf):
    print(f'K614 {verdict}: {detail}', flush=True)
    if verdict != 'GREEN':
        print(logp.read_text(errors='replace')[-2000:] if logp.exists() else '', flush=True)
    return 0 if verdict == 'GREEN' else 1


if __name__ == '__main__':
    sys.exit(main())
