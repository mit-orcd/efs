#!/usr/bin/env python3
"""Mounted cells of row K602 that run by themselves, on the cluster of listing_live.py.

outage: members 2 and 3 are stopped before the first readdir(), then after it, then after it for 25 s only,
and the errno and name counts are printed. It runs on a build with or without the repair (--base only changes what is expected).
spread: a directory changes from local to spread layout between two pages of one listing; needs the fault
build (EFS_FAULT_DIR_SPREAD_MIN).
removed: the other mount empties and removes a half-read directory; prints what the program's next calls get,
by getdents64() and by the C library's readdir().
locked: what else waits while a listing does: members 2 and 3 stopped, then creat() and stat() of another name in
the listed directory and in a neighbouring one, timed (--base: the listing stopped before its first page, the
only page that build asks for). Environment and RDMA options as for listing_live.py.
"""
import argparse
import errno
import os
import re
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from listing_live import drain, getdents, k, rdma_proof

VOTERS = {0: (1, 7), 2: (1, 7)}


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('cell', choices=('outage', 'spread', 'removed', 'locked'))
    a.add_argument('--work', type=Path, required=True)
    a.add_argument('--bind', default='127.0.0.1')
    a.add_argument('--base', action='store_true')
    a = a.parse_args()
    a.work.mkdir(parents=True, exist_ok=False)
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    if a.cell == 'spread':
        env['EFS_FAULT_DIR_SPREAD_MIN'] = '4000'
    c = k.Cluster(a.work, 'c', (1, 2, 3), env, hosts={i: a.bind for i in (1, 2, 3)})
    failed = []

    def check(name, ok, detail=''):
        print('CHECK', 'PASS' if ok else 'FAIL', name, detail, flush=True)
        if not ok:
            failed.append(name)

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == VOTERS)
        m1 = k.Mount(c, 1, 'mnt', env=dict(env, EFS_TRACE_READDIR='1'))
        m2 = k.Mount(c, 2, 'mnt2')

        def fill(d, names):
            with ThreadPoolExecutor(6) as pool:
                list(pool.map(lambda n: os.close(os.open(d / n, os.O_CREAT | os.O_WRONLY, 0o644)), names))

        def made(name, count):
            d = m1.path / name
            d.mkdir()
            names = [f'f{i:07d}' for i in range(count)]
            fill(d, names)
            return d, set(names)

        if a.cell == 'outage':
            for when in ('before the first readdir', 'after the first readdir', 'after it, back after 25 s'):
                d, want = made(when.split()[-1] if when[-1] == 's' else when.split()[0], 10000)
                fd, seen, failed_with = os.open(d, os.O_RDONLY | os.O_DIRECTORY), [], None
                if when.startswith('after'):
                    seen += [n for n, _ in getdents(fd)]
                had = len(seen)
                for i in (2, 3):
                    c.procs[i].send_signal(signal.SIGSTOP)
                back = threading.Timer(25, lambda: [c.procs[i].send_signal(signal.SIGCONT) for i in (2, 3)])
                if when.endswith('25 s'):
                    back.start()
                t = time.monotonic()
                try:
                    while (got := getdents(fd)) is not None:
                        seen += [n for n, _ in got]
                except OSError as e:
                    failed_with = e.errno
                finally:
                    back.cancel()
                    for i in (2, 3):
                        c.procs[i].send_signal(signal.SIGCONT)
                dt = time.monotonic() - t
                during = len(seen)
                c.wait_voters((1, 2, 3), lambda i, v: v == VOTERS)
                seen += drain(fd)
                os.close(fd)
                print(f'OUTAGE {when}: had {had}, errno {errno.errorcode.get(failed_with)} after {during} names and '
                      f'{dt:.1f} s; same handle then ends at {len(seen)}', flush=True)
                # The first readdir() ends EIO at 30 s on either build. A later one needs no member without the
                # repair (the first held every name); with it, it asks for a page and waits as the first one does.
                want_errno = (errno.EIO if when.startswith('before') else
                              None if a.base or when.endswith('25 s') else errno.EIO)
                check(f'members stopped {when}', failed_with == want_errno and sorted(seen) == sorted(want))
        elif a.cell == 'removed':
            for how in ('getdents64', 'readdir'):
                d, want = made(how, 10000)
                if how == 'getdents64':
                    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
                    seen = [n for n, _ in getdents(fd)]
                else:
                    it = os.scandir(d)          # opendir() + readdir(); raises only when errno is set
                    seen = [next(it).name]
                had = len(seen)
                with ThreadPoolExecutor(6) as pool:
                    list(pool.map(lambda n: os.unlink(m2.path / how / n), want))
                os.rmdir(m2.path / how)
                failed_with = None
                try:
                    if how == 'getdents64':
                        while (got := getdents(fd)) is not None:
                            seen += [n for n, _ in got]
                    else:
                        seen += [e.name for e in it]
                except OSError as e:
                    failed_with = e.errno
                if how == 'getdents64':
                    os.close(fd)
                print(f'REMOVED {how}: had {had}, then errno {errno.errorcode.get(failed_with)}, {len(seen)} names in all',
                      flush=True)
                # Without the repair the handle holds every name. With it the next page is asked: ENOENT,
                # which readdir() reports as the end of the directory.
                expect = errno.ENOENT if how == 'getdents64' and not a.base else None
                check(f'directory removed during a listing, {how}', failed_with == expect
                      and (sorted(seen) == sorted(want) if a.base else len(seen) < len(want)))
        elif a.cell == 'locked':
            for ops in (('creat', 'stat'), ('stat',)):
                tag = '-'.join(ops)
                dirs = {}
                for where in ('same', 'near'):
                    d, _ = made(f'{where}-{tag}', 10000 if where == 'same' else 1)
                    os.close(os.open(m2.path / d.name / 'other', os.O_CREAT | os.O_WRONLY, 0o644))  # not cached here
                    dirs[where] = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
                listing = os.open(m1.path / f'same-{tag}', os.O_RDONLY | os.O_DIRECTORY)
                if not a.base:
                    getdents(listing)
                took = {}

                def timed(what, call):
                    t, err = time.monotonic(), None
                    try:
                        call()
                    except OSError as e:
                        err = errno.errorcode.get(e.errno)
                    took[what] = (round(time.monotonic() - t, 1), err)

                calls = {'creat': lambda fd: os.close(os.open(f'new', os.O_CREAT | os.O_WRONLY, 0o644, dir_fd=fd)),
                         'stat': lambda fd: os.stat('other', dir_fd=fd)}
                threads = [threading.Thread(target=timed, args=('listing', lambda: drain(listing)))]
                threads += [threading.Thread(target=timed, args=(f'{op} {where}', lambda op=op, fd=fd: calls[op](fd)))
                            for op in ops for where, fd in dirs.items()]
                for i in (2, 3):
                    c.procs[i].send_signal(signal.SIGSTOP)
                back = threading.Timer(90, lambda: [c.procs[i].send_signal(signal.SIGCONT) for i in (2, 3)])
                back.start()
                try:
                    threads[0].start()
                    for th in threads[1:]:
                        time.sleep(1)       # the listing holds the directory; a creat() queues before the stat()
                        th.start()
                    for th in threads:
                        th.join(300)
                finally:
                    back.cancel()
                    for i in (2, 3):
                        c.procs[i].send_signal(signal.SIGCONT)
                for fd in [listing, *dirs.values()]:
                    os.close(fd)
                c.wait_voters((1, 2, 3), lambda i, v: v == VOTERS)
                print(f'LOCKED {tag}: ' + ', '.join(f'{k_} {s_} s {e}' for k_, (s_, e) in sorted(took.items())), flush=True)
                check(f'calls beside a waiting listing ended, {tag}', len(took) == len(threads))
        else:
            def sources(d):
                ino = os.stat(d).st_ino
                return [int(x) for ln in m1.text().splitlines()
                        if 'readdir-trace client' in ln and f' parent={ino} ' in ln and ' rc=0 ' in ln
                        for x in re.findall(r' next=(\d+)/', ln)]

            for when in ('finished', 'running'):
                d, want = made(when, 3000)
                fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
                seen = [n for n, _ in getdents(fd)]
                before = sources(d)
                other = threading.Thread(target=fill, args=(m2.path / when, [f'a{i:07d}' for i in range(3000)]))
                other.start()
                if when == 'finished':
                    other.join(600)
                    time.sleep(30)
                while (got := getdents(fd)) is not None:
                    seen += [n for n, _ in got]
                    if other.is_alive():
                        time.sleep(0.5)
                other.join(600)
                os.close(fd)
                after = sources(d)[len(before):]
                check(f'layout changes between pages, spreading {when}',
                      before == [0] and max(after) > 0 and len(seen) == len(set(seen)) and want <= set(seen),
                      f'source before {before}, highest after {max(after)}, {len(seen)} names, '
                      f'{len(after)} later requests, missing {len(want - set(seen))}')
    finally:
        c.stop_all()
        if env['EFS_TRANSPORT'] == 'rdma':
            rdma_proof(c, check)
    print('RESULT', 'FAIL ' + ', '.join(failed) if failed else 'PASS', flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
