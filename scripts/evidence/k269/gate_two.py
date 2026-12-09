#!/usr/bin/env python3
"""K269 gate on a real cluster, two client hosts: gate_two.py A|B MOUNT ROUNDS PORT [PEER_ADDR]

A (writes) listens on PORT; B (other host, mount on another member) connects to PEER_ADDR:PORT. Per round A sends the
operation and its expected state after the operation and fsync(); B stat()s the file twice before (so a stored answer
exists) and at once after, and read()s the touched block with O_DIRECT. Same operations and checks as gate_stress.py.
Exit 0 only when no round showed an old size, mode, mtime, ctime or byte."""
import json, mmap, os, socket, sys, time

role, mnt, rounds, port = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
BLOCK, BASE, EPOCH = 4096, 8 << 20, 100
MODES = [0o600, 0o640, 0o644, 0o664]
T0 = 1_700_000_000 * 10**9


def line(sock_file):
    return json.loads(sock_file.readline())


if role == 'A':
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('', port)); srv.listen(1)
    conn, _ = srv.accept(); f = conn.makefile('rw')
    size = mdl = shrinks = 0
    run = int(time.time())  # new file names every run: a file left by an earlier run is longer than BASE
    for n in range(rounds):
        if n % EPOCH == 0:
            name = f'g{run}_{n // EPOCH}'
            fa = os.open(f'{mnt}/{name}', os.O_RDWR | os.O_CREAT, 0o644)
            fap = os.open(f'{mnt}/{name}', os.O_WRONLY | os.O_APPEND)
            os.pwrite(fa, os.urandom(BASE), 0); os.fchmod(fa, 0o644); os.fsync(fa)
            size, mdl, shrinks = BASE, 0o644, 0
            f.write(json.dumps({'new': name}) + '\n'); f.flush(); line(f)
        op = n % 7
        if op == 2 and shrinks >= 8:
            op = 0
        f.write(json.dumps({'pre': n}) + '\n'); f.flush(); line(f)  # B stat()s twice
        data = (b'%08d' % n) * (BLOCK // 8)
        at, want, mt = None, None, None
        try:
            if op == 0: os.write(fap, data); at, want = size, data; size += BLOCK
            elif op == 1: os.pwrite(fa, data, 0); at, want = 0, data
            elif op == 2: size -= BLOCK; os.ftruncate(fa, size); shrinks += 1
            elif op == 3: os.ftruncate(fa, size + BLOCK); at, want = size, bytes(BLOCK); size += BLOCK
            elif op == 4: mt = T0 + n * 10**9; os.utime(f'{mnt}/{name}', ns=(mt, mt))
            elif op == 5: mdl = MODES[(n // 7) % 4]; os.fchmod(fa, mdl)
            else: os.pwrite(fa, data, size); at, want = size, data; size += BLOCK
            os.fsync(fa)
        except OSError as e:
            sa = os.stat(f'{mnt}/{name}'); size, mdl = sa.st_size, sa.st_mode & 0o7777
            f.write(json.dumps({'skip': n, 'errno': e.errno}) + '\n'); f.flush(); line(f)
            continue
        f.write(json.dumps({'n': n, 'op': op, 'size': size, 'mode': mdl, 'mt': mt, 'at': at,
                            'want': want.hex() if want else None}) + '\n'); f.flush()
        r = line(f)
        if not r['ok']:
            print('FAIL', r); sys.exit(1)
    f.write(json.dumps({'done': 1}) + '\n'); f.flush()
    print(f'A: {rounds} rounds done')
else:
    peer = sys.argv[5]
    for _ in range(600):
        try:
            conn = socket.create_connection((peer, port)); break
        except OSError:
            time.sleep(1)
    f = conn.makefile('rw')
    buf = mmap.mmap(-1, BLOCK)
    fd = None; before = {}; skips = 0
    while True:
        m = line(f)
        if 'done' in m:
            print(f'B: no old value in {rounds} rounds; skipped rounds {skips}'); sys.exit(0)
        if 'new' in m:
            if fd is not None: os.close(fd)
            name = m['new']
            fd = os.open(f'{mnt}/{name}', os.O_RDONLY | os.O_DIRECT)
        elif 'pre' in m:
            os.stat(f'{mnt}/{name}'); before = os.stat(f'{mnt}/{name}')
        elif 'skip' in m:
            skips += 1
        else:
            s = os.stat(f'{mnt}/{name}'); why = None
            if s.st_size != m['size']: why = ('OLD SIZE', s.st_size, m['size'])
            elif (s.st_mode & 0o7777) != m['mode']: why = ('OLD MODE', oct(s.st_mode), oct(m['mode']))
            elif m['mt'] is not None and s.st_mtime_ns != m['mt']: why = ('OLD MTIME after utimens', s.st_mtime_ns, m['mt'])
            elif m['mt'] is None and m['op'] != 5 and s.st_mtime_ns <= before.st_mtime_ns: why = ('OLD MTIME after a change', s.st_mtime_ns)
            elif s.st_ctime_ns < before.st_ctime_ns or (m['op'] != 4 and s.st_ctime_ns == before.st_ctime_ns): why = ('OLD CTIME', s.st_ctime_ns)
            elif m['want'] is not None and not (os.preadv(fd, [buf], m['at']) == BLOCK and buf[:] == bytes.fromhex(m['want'])): why = ('OLD BYTES',)
            elif m['op'] == 2 and os.preadv(fd, [buf], m['size']) != 0: why = ('bytes past the new EOF',)
            f.write(json.dumps({'ok': why is None, 'n': m['n'], 'why': why}) + '\n'); f.flush()
            if why:
                print('FAIL', m['n'], m['op'], why); sys.exit(1)
            continue
        f.write(json.dumps({'ack': 1}) + '\n'); f.flush()
