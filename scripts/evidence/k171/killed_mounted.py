#!/usr/bin/env python3
"""K171 outcome 2: a process that ends with dirty files, on a cluster that is silent or slow.

    python3 killed_mounted.py <built tree> <case> [<case> ...]

Three loopback daemons and two efs-fuse mounts (the tree's tests/k33_daemons.py; TCP). A writer process opens its
files while the cluster answers, writes in calls that return, and then ends. `gone` is the time from the signal (or
the order to exit) until the process can be waited for. `reach` is the time from the same moment until the second
mount reads exactly the bytes written; it is looked for only while the cluster answers. Cases:

  silent5, silent45  every member SIGSTOPped, then SIGKILL; members resume after 5 or 45 s. Bytes that did not reach
                     the second mount by themselves are asked for with fsync() on the first
  silent45u          as silent45, but the first mount is unmounted instead (give it last)
  kill, term, abrt, exit   every fragment PUT answered after 20 s; the writer is signalled, or exits normally
  close              20 s PUTs; the writer is in an explicit close() and gets SIGKILL 2 s into it
  dup                20 s PUTs; the writer holds three descriptors of the file and a forked child a fourth; both killed
  append             20 s PUTs; O_APPEND writer, SIGKILL
  unlinked           20 s PUTs; the file is unlinked before the writes (24 MiB), SIGKILL; bytes under the members'
                     directories before the writes and 45 s after the kill
  many               40 files, all members SIGSTOPped, SIGKILL; stat() on the mount at 2 and 20 s; resume after 70 s;
                     prints the signal's UTC time, the numbers of the files left and every log line

Prints figures; asserts nothing about them. The exit status of each efs-fuse at unmount is printed. Works under
$TMPDIR (deleted at the end); needs /dev/fuse, fusermount3 and built efsd, efs-mgmt, efs-fuse. One invocation must
stay under the host's limit: choose the cases.
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PIECE = 96 * 1024
REACH_S = 70


def content(i, n):
    return bytes([(7 * i + j) % 251 for j in range(251)]) * (n // 251 + 1)


def writer(kind, *paths):
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if kind == 'append' else 0)
    fds = [os.open(p, flags, 0o644) for p in paths]
    print('open', flush=True)
    sys.stdin.readline()
    if kind == 'unlinked':
        os.unlink(paths[0])
    for i, fd in enumerate(fds):
        data = content(i, PIECE)[:PIECE]
        for _ in range(256 if kind == 'unlinked' else 1):
            assert os.write(fd, data) == len(data)
    if kind == 'dup':
        os.dup(fds[0])
        os.dup(fds[0])
        if os.fork() == 0:
            time.sleep(300)
    print('written', flush=True)
    order = sys.stdin.readline().strip()
    if order == 'close':
        os.close(fds[0])
        print('closed', flush=True)
    elif order == 'exit':
        return
    time.sleep(300)


def main():
    if sys.argv[1] == 'writer':
        return writer(*sys.argv[2:])
    tree, cases = Path(sys.argv[1]).resolve(), sys.argv[2:]
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    assert k.fuse_ok(), 'no /dev/fuse, fusermount3 or efs-fuse'
    work = Path(tempfile.mkdtemp(prefix='efs-k171-killed-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    faults = {i: work / f'fault-n{i}' for i in (1, 2, 3)}
    procs = []

    def silent(on):
        for i in (1, 2, 3):
            c.procs[i].send_signal(signal.SIGSTOP if on else signal.SIGCONT)

    def slow(on):
        for f in faults.values():
            if on:
                tmp = f.with_suffix('.tmp')
                tmp.write_text('slow:20000 put\n')
                tmp.rename(f)
            else:
                f.unlink(missing_ok=True)

    def stored():
        out = subprocess.run(['du', '-sk', '--exclude=mnt', '--exclude=other', '--exclude=*.log', str(c.dir)],
                             capture_output=True, text=True, check=True, timeout=30).stdout
        return int(out.split()[0]) // 1024

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt', env=c.env)
        other = k.Mount(c, 2, 'other', env=c.env)
        for n, case in enumerate(cases):
            count = 40 if case == 'many' else 1
            names = [f'{case}{n}-{i}' for i in range(count)]
            kind = case if case in ('append', 'unlinked', 'dup') else 'plain'
            p = subprocess.Popen([sys.executable, __file__, 'writer', kind, *[str(m.path / x) for x in names]],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
            procs.append(p)
            assert p.stdout.readline().strip() == 'open'
            quiet = case.startswith('silent') or case == 'many'
            if quiet:
                silent(True)
            else:
                slow(True)
            seen = len(m.text())
            held = stored() if kind == 'unlinked' else 0
            p.stdin.write('go\n')
            p.stdin.flush()
            assert p.stdout.readline().strip() == 'written'
            if case == 'close':
                p.stdin.write('close\n')
                p.stdin.flush()
                time.sleep(2)
                assert p.poll() is None
            start = time.monotonic()
            if case == 'many':
                print(f'{case}: signal at {time.strftime("%H:%M:%S", time.gmtime())} UTC', flush=True)
            if case == 'exit':
                p.stdin.write('exit\n')
                p.stdin.flush()
            elif case == 'dup':
                os.killpg(p.pid, signal.SIGKILL)
            else:
                p.send_signal({'term': signal.SIGTERM, 'abrt': signal.SIGABRT}.get(case, signal.SIGKILL))
            resume_at = {'silent5': 5, 'silent45': 45, 'silent45u': 45, 'many': 70}.get(case)
            probes = [2, 20] if case == 'many' else []
            gone = None
            while gone is None or resume_at is not None:
                now = time.monotonic() - start
                if gone is None and p.poll() is not None:
                    gone = now
                    print(f'{case}: gone after {gone:.2f} s, status {p.returncode}', flush=True)
                    if not quiet and kind != 'unlinked':
                        got = (other.path / names[0]).read_bytes()
                        print(f'{case}: the second mount read when it was gone: '
                              f'{"the bytes" if got == content(0, PIECE)[:PIECE] else f"{len(got)} other bytes"}',
                              flush=True)
                if probes and now >= probes[0]:
                    at = probes.pop(0)
                    began = time.monotonic()
                    try:
                        subprocess.run(['stat', '-f', str(m.path)], timeout=10, check=True, capture_output=True)
                        subprocess.run(['stat', str(m.path)], timeout=10, check=True, capture_output=True)
                        print(f'{case}: at {at} s stat answered in {time.monotonic() - began:.2f} s', flush=True)
                    except subprocess.SubprocessError as e:
                        print(f'{case}: at {at} s stat: {type(e).__name__}', flush=True)
                if resume_at is not None and now >= resume_at:
                    silent(False)
                    print(f'{case}: members resumed at {now:.2f} s; process {"gone" if gone else "still there"}',
                          flush=True)
                    resume_at = None
                assert now < 200, 'no end 200 s after the signal'
                time.sleep(0.01)
            if kind == 'unlinked':
                time.sleep(max(0.0, 45 - (time.monotonic() - start)))
                print(f'{case}: under the members\' directories {held} MiB before the writes, {stored()} MiB '
                      f'45 s after the kill', flush=True)
            else:
                left = dict(enumerate(names))
                limit = {'silent45u': 70, 'many': 130}.get(case, REACH_S + (100 if quiet else 0))
                while left and time.monotonic() - start < limit:
                    for i, name in list(left.items()):
                        try:
                            if (other.path / name).read_bytes() == content(i, PIECE)[:PIECE]:
                                del left[i]
                        except OSError:
                            pass
                    time.sleep(0.2)
                if left:
                    print(f'{case}: {len(left)} of {count} files not on the second mount after '
                          f'{time.monotonic() - start:.1f} s' + (f': {sorted(left)}' if case == 'many' else ''), flush=True)
                    for i, name in list(left.items())[:0 if case == 'silent45u' else 4]:
                        try:
                            fd = os.open(m.path / name, os.O_WRONLY)
                            try:
                                os.fsync(fd)
                            finally:
                                os.close(fd)
                            same = (other.path / name).read_bytes() == content(i, PIECE)[:PIECE]
                            print(f'{case}: {name} after fsync() on the first mount: {"the bytes" if same else "no"}',
                                  flush=True)
                        except OSError as e:
                            print(f'{case}: {name}: fsync() errno {e.errno}', flush=True)
                else:
                    print(f'{case}: reach {time.monotonic() - start:.2f} s ({count} file(s))', flush=True)
            if kind == 'dup':
                print(f'{case}: process group {"gone" if subprocess.run(["pgrep", "-g", str(p.pid)], capture_output=True).returncode else "still there"}',
                      flush=True)
            slow(False)
            lines = [x for x in m.text()[seen:].splitlines()
                     if any(w in x for w in ('flush-meta', 'sync-fail', 'report-sync', 'flush-behind', 'dcache-inode-gone',
                                             'force-discard', 'AddressSanitizer'))]
            shown = len(lines) if case == 'many' else 4
            for x in lines[:shown]:
                print(f'    {x[:200]}', flush=True)
            if len(lines) > shown:
                print(f'    ({len(lines)} such lines)', flush=True)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            if case == 'silent45u':
                began, seen = time.monotonic(), len(m.text())
                m.close()
                print(f'{case}: unmount of the first mount: efs-fuse exit {m.p.returncode} after '
                      f'{time.monotonic() - began:.2f} s', flush=True)
                got = (other.path / names[0]).read_bytes()
                print(f'{case}: the second mount then reads '
                      f'{"the bytes" if got == content(0, PIECE)[:PIECE] else f"{len(got)} other bytes"}', flush=True)
                for x in [x for x in m.logp.read_text(errors="replace")[seen:].splitlines() if 'force-discard' in x][:3]:
                    print(f'    {x[:200]}', flush=True)
                return
        new = m.path / 'after'
        with open(new, 'wb') as f:
            f.write(b'after' * 1000)
            f.flush()
            os.fsync(f.fileno())
        assert (other.path / 'after').read_bytes() == b'after' * 1000
        print('a new file was written, synced and read on the second mount', flush=True)
        for mount in (m, other):
            began = time.monotonic()
            mount.close()
            print(f'unmount {mount.path.name}: efs-fuse exit {mount.p.returncode} after '
                  f'{time.monotonic() - began:.2f} s', flush=True)
    finally:
        for p in procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for p_ in list(c.procs.values()):
            p_.send_signal(signal.SIGCONT)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
