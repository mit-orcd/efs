#!/usr/bin/env python3
"""trace_extend_reader.py FILE: adds the trace used on the K201 page to a copy of K190's reader reproducer
(`git show 42ec869ce:scripts/evidence/k190/extend_reader.py > FILE`). The writer mount runs with EFS_DCACHE_TRACE=1, each
read with zeros prints the file, inode, chunks and times and reads again until right, and the logs of such a run are
copied to $K190_OUT."""
import sys
from pathlib import Path
p = Path(sys.argv[1]); s = p.read_text()
def sub(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
sub("import collections, errno, faulthandler, hashlib, os, shutil, sys, tempfile, threading, time\n",
    "import collections, datetime, errno, faulthandler, hashlib, os, shutil, sys, tempfile, threading, time\n")
sub("CHUNK = 128 * 1024\n", """CHUNK = 128 * 1024


def stamp(t=None):
    return datetime.datetime.utcfromtimestamp(time.time() if t is None else t).strftime('%H:%M:%S.%f')[:-3]


def zeros(got, off):
    return sorted({(off + i) // CHUNK for i in range(0, len(got) - len(got) % BLOCK, BLOCK)
                   if not any(got[i:i + BLOCK])})
""")
sub("mounts = [Mount(c, i, f'x-{i}', env=env) for i in (1, 2)]",
    "mounts = [Mount(c, 1, 'x-1', env=dict(env, EFS_DCACHE_TRACE='1')), Mount(c, 2, 'x-2', env=env)]")
sub("""                                if zero:
                                    n['reads with zeros'] += 1
""", """                                if zero:
                                    ended = time.time()
                                    st = os.fstat(f.fileno())
                                    print('trace: ' + name + ' ino ' + str(st.st_ino) + ' pread(' + str(size - off) +
                                          ', ' + str(off) + ') began ' + stamp(ended - took) + ' ended ' + stamp(ended) +
                                          ' size ' + str(size) + ' zero chunks ' + str(zeros(got, off)), flush=True)
                                    for again in range(200):
                                        with open(B.path / name, 'rb', buffering=0) as g:
                                            back = os.pread(g.fileno(), size - off, off)
                                        left = zeros(back, off)
                                        if again < 3 or not left:
                                            print('trace:   reread ' + str(again) + ' at ' + stamp() + ' zero chunks ' +
                                                  str(left) + ' bytes right ' + str(back == data[off:off + len(back)]),
                                                  flush=True)
                                        if not left:
                                            break
                                        time.sleep(0.001)
                                    n['reads with zeros'] += 1
""")
sub("""        shutil.rmtree(work, ignore_errors=True)
""", """        if n['reads with zeros']:
            out = Path(os.environ['K190_OUT'])
            out.mkdir(parents=True, exist_ok=True)
            for log in Path(c.dir).glob('*.log'):
                shutil.copy(log, out / log.name)
        shutil.rmtree(work, ignore_errors=True)
""")
p.write_text(s)
