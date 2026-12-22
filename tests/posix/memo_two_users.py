#!/usr/bin/env python3
"""As root, two allow_other mounts A and B: after root's chmod()/chown() of a directory on A returned, does a
second user (65533) on B still get the old answer? The user's process stays alive, so prime and probe fit inside
the 50 ms lookup memo. Usage: memo_root.py MOUNT_A MOUNT_B"""
import collections, errno, json, os, stat, sys, time
from pathlib import Path
B = 65533
da, db = Path(sys.argv[1]) / 'memo', Path(sys.argv[2]) / 'memo'
def run(op):
    try:
        if op == 'prime':
            os.stat(db / 'f'); return 'ok'
        if op == 'stat d':
            st = os.stat(db); return 'uid=%d mode=%o' % (st.st_uid, stat.S_IMODE(st.st_mode))
        if op == 'listdir d': os.listdir(db)
        elif op == 'access d': return 'granted' if os.access(db, os.R_OK | os.X_OK) else 'refused'
        elif op == 'stat d/f': os.stat(db / 'f')
        elif op == 'open d/f': os.close(os.open(db / 'f', os.O_RDONLY))
        elif op == 'create in d': os.close(os.open(db / 'new', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        return 'granted'
    except OSError as e:
        return errno.errorcode[e.errno]
cr, pw = os.pipe(); pr, cw = os.pipe()
if os.fork() == 0:
    os.close(pw); os.close(pr); os.setgroups([]); os.setgid(B); os.setuid(B)
    for line in os.fdopen(cr):
        os.write(cw, (run(line.strip()) + '\n').encode())
    os._exit(0)
os.close(cr); os.close(cw); answers = os.fdopen(pr)
def ask(op):
    os.write(pw, (op + '\n').encode()); return answers.readline().strip()
da.mkdir(); (da / 'f').write_bytes(b'x'); (da / 'f').chmod(0o644)
# (name, state before, state after) of the directory: (owner, mode)
cases = (('chmod 755->700', (0, 0o755), (0, 0o700)), ('chown B->root, mode 700', (B, 0o700), (0, 0o700)))
for cname, old, new in cases:
    for probe in ('stat d', 'listdir d', 'access d', 'stat d/f', 'open d/f', 'create in d'):
        got = collections.Counter()
        for i in range(100):
            os.chown(da, old[0], -1); os.chmod(da, old[1]); (da / 'new').unlink(missing_ok=True)
            assert ask('prime') == 'ok'
            if new[0] != old[0]: os.chown(da, new[0], -1)
            else: os.chmod(da, new[1])
            got[ask(probe)] += 1
        print('MEMOR', cname, '| second user', probe, dict(got), flush=True)
