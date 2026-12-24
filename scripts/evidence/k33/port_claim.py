#!/usr/bin/env python3
"""python3 scripts/evidence/k33/port_claim.py [TESTS_DIR] (Linux). 600 times, 8 processes make a 6-member Cluster() at
the same moment (no daemons): no port may be in two of them, and a listener as efsd's must bind beside each claim.
Then a port this script listens on: the harness's report of who has it."""
import multiprocessing as mp, os, shutil, socket, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parents[3] / 'tests'))
os.environ.pop('EFS_STORE_ROOT', None)
import k33_daemons as k


def one(work, go, out, done):
    go.wait()
    c = k.Cluster(work, 'c', [1, 2, 3, 4, 5, 6], dict(os.environ))
    ok = True
    for p in c.ports.values():
        s = k.hold_port('127.0.0.1', p)     # what efsd does: SO_REUSEADDR, bind, listen
        try:
            s.listen()
        except (OSError, AttributeError):
            ok = False
        finally:
            s and s.close()
    out.put((list(c.ports.values()), ok))
    done.wait()


def main():
    dup = deaf = 0
    for _ in range(600):
        work = Path(tempfile.mkdtemp())
        go, done, out = mp.Event(), mp.Event(), mp.Queue()
        ps = []
        for i in range(8):
            (work / str(i)).mkdir()
            ps.append(mp.Process(target=one, args=(work / str(i), go, out, done)))
            ps[-1].start()
        go.set()
        got = [out.get(timeout=60) for _ in ps]
        done.set()
        for p in ps:
            p.join()
        ports = [p for g, _ in got for p in g]
        dup += len(ports) > len(set(ports))
        deaf += not all(ok for _, ok in got)
        shutil.rmtree(work)
    print('%d of 600 starts had a port in two clusters; %d had a claim a daemon could not listen beside' % (dup, deaf))
    if hasattr(k.Cluster, 'port_holder'):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            s.listen()
            c = k.Cluster.__new__(k.Cluster)
            c.last_run = lambda i: 'bind failed for 127.0.0.1:%d: Address already in use\n' % s.getsockname()[1]
            said = c.port_holder(1)
            print(said)
            assert 'LISTEN' in said and 'pid=%d' % os.getpid() in said and c.port_holder(1) == ''
    return 1 if dup or deaf else 0


if __name__ == '__main__':
    sys.exit(main())
