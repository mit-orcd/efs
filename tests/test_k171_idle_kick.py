#!/usr/bin/env python3
"""K201/K171: a writer that makes no further call still gets its file published when a late upload ends.

Three loopback daemons, a writing mount (tests/faults/fullwait-client) and a reading mount. The writer makes one 1 MiB
write() and then does nothing: no fsync(), no close(). The upload of chunk 0 is held in the client
(EFS_FAULT_U1_HOLD), so every REPORT meanwhile leaves the write() out (a write() is published whole or not at all) and
the reading mount does not see it. Required: once the upload is released, the reading mount reads the bytes, with
nothing called on the writer's descriptor. Without the kick on the last closed PUT window nothing sends that REPORT and
this fails.
The buffer is page-aligned so that the write() is one FUSE request and all eight of its chunks are uploaded at once: from
an unaligned buffer the kernel sends two requests, and the chunk they share is uploaded only by a later drain or flush.
The idle-only case forbids a sync REPORT until the independent observation proves publication. The overlap case
allows recall to publish while the mounted reader is waiting. Both require an explicit release before the hold expires (8 s).
Skipped (NOTRUN) without FUSE."""
import mmap, os, re, select, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

k.FUSE = k.root / 'tests/faults/fullwait-client'
MB = 1 << 20
BOUND_S = 10  # for each observation below; the passing run needs well under 1 s for each


def until(what, condition):
    end = time.monotonic() + BOUND_S * k.SLOW
    while not condition():
        assert time.monotonic() < end, f'not within {BOUND_S} s: {what}'
        time.sleep(0.02)  # observation only: another process's log and another mount's content


def first_write(path):
    with open(path, 'rb', buffering=0) as f:
        return os.pread(f.fileno(), MB, 0)


def main():
    if not sys.platform.startswith('linux') or not k.fuse_ok():
        print('K171 idle kick: NOTRUN (FUSE unavailable)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k171-idle-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'idle', [1, 2, 3], env)
    observer = None
    hold = work / 'hold'
    retained = work.with_name(work.name + '-logs')
    cleanup_errors = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        writer = k.Mount(c, 1, 'writer', env={**env, 'EFS_FAULT_U1_HOLD': str(hold), 'EFS_DCACHE_TRACE': '1'})
        reader = k.Mount(c, 2, 'reader', env=dict(env, EFS_DCACHE_TRACE='1'))
        image = work / 'committed'
        helper = k.root / 'tests/live/k201_committed_read'
        assert os.access(helper, os.X_OK), f'missing test prerequisite {helper}'
        observer = subprocess.Popen([helper, c.ep(1), image], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, text=True, env=env)
        def reply(expected, end):
            assert select.select([observer.stdout], [], [], max(0, end-time.monotonic()))[0], expected
            actual = observer.stdout.readline()
            assert actual == expected, (expected, actual, observer.poll())
        reply('observer ready\n', time.monotonic() + BOUND_S * k.SLOW)
        def committed(ino, end):
            print(ino, file=observer.stdin, flush=True)
            reply('read complete\n', end)
            return image.read_bytes()
        for mode in ('idle', 'overlap'):
            path = writer.path / mode
            fifo = work / (mode + '.release')
            os.mkfifo(fifo)
            release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
            fd = k.cached(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            thread = None
            try:
                data = os.urandom(MB)
                with mmap.mmap(-1, MB) as aligned:
                    aligned.write(data)
                    ino = os.fstat(fd).st_ino
                    hold.write_text(f'detached 0 {fifo}\n')
                    assert os.pwrite(fd, aligned, 0) == MB
                until('chunk 0 held', lambda: Path(f'{fifo}.ready').exists())
                stored = rf'dcache ino={ino} ci=(\d+) put-(?:record|SKIP-old)'
                until('chunks 1 to 7 uploaded',
                      lambda: {str(i) for i in range(1, 8)} <= set(re.findall(stored, writer.text())))
                assert committed(ino, time.monotonic() + BOUND_S*k.SLOW) == b''
                answer = []
                if mode == 'overlap':
                    def read_peer():
                        try:
                            answer.append(first_write(reader.path / mode))
                        except BaseException as exc:
                            answer.append(exc)
                    thread = threading.Thread(target=read_peer)
                    thread.start()
                    reader.wait_log(rf'delegation metadata ino={ino} .*phase=4 barrier=1', timeout=BOUND_S)
                    assert thread.is_alive() and not answer
                mark = len(writer.text())
                os.write(release, b'R')
                until('the held upload released', lambda: 'u1-released phase=detached' in writer.text()[mark:])
                assert re.search(rf'u1-released phase=detached ino={ino} ci=0 rc=0\n', writer.text()[mark:])
                began = time.monotonic()
                end = began + BOUND_S*k.SLOW
                if mode == 'idle':
                    reads = 0
                    last = None
                    last_at = began
                    while time.monotonic() < end:
                        last = committed(ino, end)
                        reads += 1
                        last_at = time.monotonic()
                        if last == data:
                            break
                        time.sleep(min(0.02, max(0, end-last_at)))
                    assert reads and last == data, (
                        'idle kick did not commit the whole image', reads, len(last or b''),
                        'last completed observation after release', last_at-began)
                    assert ' sync=1 rc=' not in writer.text()
                    assert first_write(reader.path / mode) == data
                else:
                    thread.join(max(0, end-time.monotonic()))
                    assert not thread.is_alive() and answer == [data], (mode, len(answer))
                assert time.monotonic() <= end, mode
                print(f'{mode} observed all {MB} bytes in {time.monotonic()-began:.3f}s', flush=True)
            finally:
                # Unblock only this case before joining the reader and closing its writer.
                for fn,args in [(os.write,(release,b'R')), (os.close,(release,))]:
                    try: fn(*args)
                    except OSError as exc: cleanup_errors.append(exc)
                if thread:
                    thread.join(BOUND_S*k.SLOW)
                    if thread.is_alive(): cleanup_errors.append(RuntimeError('reader remained active'))
                try: os.close(fd)
                except OSError as exc: cleanup_errors.append(exc)
        reader.close()
        writer.close()
    finally:
        primary = sys.exc_info()[1]
        if observer is not None:
            try:
                observer.stdin.close()
                if observer.wait(timeout=BOUND_S*k.SLOW): cleanup_errors.append(RuntimeError('observer failed'))
            except BaseException as exc:
                cleanup_errors.append(exc)
                if observer.poll() is None: observer.kill(); observer.wait()
        try: c.stop_all()
        except BaseException as exc: cleanup_errors.append(exc)
        try:
            retained.mkdir()
            for log in c.dir.glob('*.log'): shutil.copyfile(log, retained/log.name)
            print(f'K171 logs retained in {retained}', flush=True)
        except BaseException as exc: cleanup_errors.append(exc)
        if primary or cleanup_errors:
            print(f'kept {work}; cleanup errors {cleanup_errors}', file=sys.stderr)
        else:
            shutil.rmtree(work)
        if cleanup_errors and primary is None: raise RuntimeError(cleanup_errors)
    print('K171 idle kick and overlapping remote read PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
