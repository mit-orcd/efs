#!/usr/bin/env python3
"""A member at its connection cap answers every queued dial at once, without spinning.

One efsd, its cap (EFS_SERVER_MAX_CONNS) filled with idle connections. Then:
  queued   QUEUED dials at once: the last one is closed within BOUND_S (with a 10 ms sleep after each refusal the
           accept loop answered at most 100 a second, and a new mount behind 350 dials heard nothing for 3.5 s);
  freed    one held connection is closed: the next dial is accepted (not closed) within BOUND_S;
  idle     nobody dials for 2 s: the accept loop's thread uses no CPU to speak of;
  log      300 refusals are one accept-starved line, not one each;
  churn    places freed and taken again a hundred times in about a second: at most one line a second, the next one
           with the number of changes not printed.
Linux (the thread's CPU time is read from /proc). Needs a descriptor limit above the cap."""
import os, re, resource, socket, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, SLOW  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CAP = int(re.search(r'define EFS_SERVER_MAX_CONNS (\d+)', (ROOT / 'src/server/server_internal.h').read_text()).group(1))
QUEUED, BOUND_S = 300, 1.0 * SLOW


def closed(s, wait):
    """True if the member closed s within `wait` seconds (it sends nothing to a connection that said nothing)."""
    s.settimeout(wait)
    try:
        return s.recv(1) == b''
    except socket.timeout:
        return False
    except ConnectionError:
        return True


def main():
    if sys.platform != 'linux':
        print('NOTRUN (Linux only)')
        return 0
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard < CAP + QUEUED + 100:
        print(f'NOTRUN (descriptor limit {hard} below the cap)')
        return 0
    resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
    fails = []

    def check(ok, what):
        print(('ok    ' if ok else 'FAIL  ') + what, flush=True)
        if not ok:
            fails.append(what)

    with tempfile.TemporaryDirectory(prefix='cap-') as d:
        work = Path(d)
        (work / 'c').mkdir()
        c = Cluster(work / 'c', 'cap', [1], dict(os.environ))
        c.start(1)
        log, held, queue = c.dir / 'n1.log', [], []
        addr = ('127.0.0.1', c.ports[1])

        def starved_lines():
            return log.read_text(errors='replace').count('accept-starved:')
        try:
            end = time.monotonic() + 30 * SLOW
            while True:   # start() returns before the listener is up
                try:
                    socket.create_connection(addr, timeout=10).close()
                    break
                except ConnectionError:
                    assert time.monotonic() < end, 'the member never listened'
                    time.sleep(0.05)
            while len(held) < CAP + 1:   # until one is refused
                held.append(socket.create_connection(addr, timeout=10))
                if len(held) % 512 == 0 or len(held) >= CAP:
                    if closed(held[-1], 0.02):
                        held.pop().close()
                        break
            assert len(held) >= CAP - 8, f'the cap was not reached as expected: {len(held)} of {CAP} held'
            before = starved_lines()

            t0 = time.monotonic()
            queue = [socket.create_connection(addr, timeout=30) for _ in range(QUEUED)]
            refused = sum(closed(s, max(0.01, 30 - (time.monotonic() - t0))) for s in queue)
            took = time.monotonic() - t0
            check(refused == QUEUED and took <= BOUND_S,
                  f'queued: {refused} of {QUEUED} dials closed, the last after {took:.2f} s (bound {BOUND_S:.1f})')

            held.pop(0).close()   # the first one: surely accepted, so this frees a place
            time.sleep(0.5)   # its thread ends and frees the place
            t0 = time.monotonic()
            s = socket.create_connection(addr, timeout=10)
            kept = not closed(s, BOUND_S)
            check(kept, f'freed: the dial that found a free place was {"kept" if kept else "closed"}')
            held.append(s)

            tid = os.listdir(f'/proc/{c.procs[1].pid}/task')
            main_tid = str(c.procs[1].pid)   # the accept loop is the main thread
            assert main_tid in tid

            def ticks():
                f = Path(f'/proc/{main_tid}/task/{main_tid}/stat').read_text().rsplit(') ', 1)[1].split()
                return int(f[11]) + int(f[12])
            a = ticks()
            time.sleep(2)
            used = (ticks() - a) / os.sysconf('SC_CLK_TCK')
            check(used < 0.1, f'idle: the accept thread used {used:.2f} s of CPU in 2 s with nobody dialing')

            lines = starved_lines() - before
            check(lines <= 4, f'log: {lines} accept-starved lines for {QUEUED} refusals')

            time.sleep(1.1)
            before, t0, changes = starved_lines(), time.monotonic(), 0
            for _ in range(100):
                held.pop(0).close()
                time.sleep(0.005)
                s = socket.create_connection(addr, timeout=10)   # takes the freed place: cleared
                held.append(s)
                over = socket.create_connection(addr, timeout=10)   # refused: set again
                changes += 2 * closed(over, BOUND_S)
                over.close()
            span = time.monotonic() - t0
            time.sleep(2)   # a change held back is printed once the second is over
            lines = starved_lines() - before
            text = log.read_text(errors='replace')
            unprinted = sum(map(int, re.findall(r'(\d+) changes not printed', text)))
            check(changes >= 100 and lines <= int(span) + 2 and unprinted >= changes // 2,
                  f'churn: about {changes} changes in {span:.2f} s: {lines} lines, {unprinted} changes counted as not printed')
        finally:
            for s in held + queue:
                s.close()
            c.stop_all()
    print(f'{len(fails)} failed')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
