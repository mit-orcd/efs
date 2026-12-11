#!/usr/bin/env python3
"""K268: stop and restart members one at a time while a mount creates files and directories and renames them.

  hung     one metadata leader is stopped (SIGSTOP) and 1 s later the other two are restarted one after the other,
           the other group's leader (which forwards to the stopped one) first; the mount sits on the third member.
           Clusters where one member leads both groups are thrown away.
  healthy  control: no member is stopped; all three are restarted one after the other, ROUNDS times

For each restart: calls blocked for over 0.5 s at the SIGTERM, seconds to exit, exit status and the outcome in efsd.exit, restart, then wait until a new
mkdir() through the mount succeeds. At the end the hung member is resumed and every directory whose mkdir() or
rename() returned 0 is looked up. Prints one JSON line. Needs `make EFS_FAULTS=1 all tests/faults/efsd`, FUSE and
EFS_STORE_ROOT. Usage: rolling.py hung|healthy [rounds]"""
import collections, errno, json, os, shutil, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount

mode = sys.argv[1]
assert mode in ('hung', 'healthy'), __doc__
rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 1
stop = threading.Event()
answers, made, since = collections.Counter(), [], {}


def load(root, t):
    i = 0
    while not stop.is_set():
        i += 1
        d = root / f'w{t}' / f'd{i}'
        f = root / f'w{(t + 1) % 8}' / f'f{t}-{i}'
        for name, op, path in (('create', lambda: os.close(os.open(f, os.O_CREAT | os.O_WRONLY)), f),
                               ('mkdir', lambda: os.mkdir(d), d),
                               ('rename', lambda: os.rename(d, f'{d}r'), Path(f'{d}r'))):
            since[t] = time.monotonic()
            try:
                op()
                answers[f'{name} ok'] += 1
                made.append((name, d, path))
            except OSError as e:
                answers[f'{name} {errno.errorcode.get(e.errno, e.errno)}'] += 1
                time.sleep(0.05)
                break
            finally:
                since.pop(t, None)


def serving(root, tag):
    end = time.monotonic() + 90
    while True:
        try:
            os.mkdir(root / tag)
            return
        except FileExistsError:
            return
        except OSError:
            assert time.monotonic() < end, f'no mkdir() succeeded in 90 s after {tag}'
            time.sleep(0.2)


def once():
    stop.clear()   # a thrown-away cluster set it
    work = Path(tempfile.mkdtemp(prefix='efs-k268-roll-'))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = Cluster(work, 'c', (1, 2, 3), env)
    out, hung, threads = {'mode': mode, 'restarts': []}, None, []
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        led = c.leader_placement(1)
        if mode == 'hung' and led[0] == led[2]:
            return False
        down = led[2] if mode == 'hung' else None
        others = [led[0], ({1, 2, 3} - {led[0], led[2]}).pop()] if down else [1, 2, 3]
        m = Mount(c, others[-1], 'roll')
        for t in range(8):
            os.mkdir(m.path / f'w{t}')
        threads = [threading.Thread(target=load, args=(m.path, t), daemon=True) for t in range(8)]
        for t in threads:
            t.start()
        time.sleep(1)
        if down:
            hung = c.procs.pop(down)
            hung.send_signal(signal.SIGSTOP)
            out['hung'] = down
            time.sleep(1)
        for r in range(rounds):
            for n in others:
                p = c.procs.pop(n)
                blocked = sum(time.monotonic() - at > 0.5 for at in list(since.values()))
                start = time.monotonic()
                p.send_signal(signal.SIGTERM)
                rc = p.wait(timeout=90)
                took = round(time.monotonic() - start, 2)
                record = (c.dir / f'n{n}/log/efsd.exit').read_text()
                outcome = [l.split('=', 1)[1] for l in record.splitlines() if l.startswith('outcome=')]
                c.start(n)
                c.wait_log(n, r'raft-host: up ')
                serving(m.path, f'back-{r}-{n}')
                out['restarts'].append({'member': n, 'blocked': blocked, 'exit_s': took, 'rc': rc, 'outcome': outcome[0]})
                print('restart', json.dumps(out['restarts'][-1]), flush=True)
                time.sleep(1)
        if hung:
            hung.send_signal(signal.SIGCONT)
            c.procs[down] = hung
            hung = None
        stop.set()
        for t in threads:
            t.join(90)
        out['left_blocked'] = sum(t.is_alive() for t in threads)
        serving(m.path, 'end')
        # a directory made by mkdir() may since have been renamed, even by a rename() that returned an error
        lost = [str(p) for name, d, p in made if not p.exists() and not (name == 'mkdir' and Path(f'{d}r').exists())]
        out.update(answers=dict(sorted(answers.items())), succeeded_but_missing=len(lost))
        print(json.dumps(out), flush=True)
        return True
    finally:
        stop.set()
        if hung:
            hung.kill()
            hung.wait()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    assert any(once() for _ in range(8)), 'one member led both groups in 8 clusters'
