# probe.py FILES DEEP, run in a built tree root (make all tests/faults/efsd) with EFS_STORE_ROOT, TMPDIR and
# EFS_MOUNT_ROOT set: FILES one-write+fsync files of 128 KiB; for the first DEEP files that leave other than one set
# of 3 fragment files, look closely. Keeps store and logs. EFS_DCACHE_TRACE=1 adds the client's per-chunk trace.
from pathlib import Path
sys.path[:0] = ['tests', 'scripts']
import k33_daemons as k
NF, DEEP = int(sys.argv[1]), int(sys.argv[2])
work = Path(tempfile.mkdtemp(prefix='efs-p3-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', [1, 2, 3], env)
def fragments():
    out = {}
    for i in (1, 2, 3):
        for p in (c.dir / f'n{i}').resolve().rglob('0.*.*'):
            _, fi, gen = p.name.split('.')
            out[(gen, int(fi))] = (i, p)
    return out
def data(n): return hashlib.shake_256(b'f%d' % n).digest(128 * 1024)
def T(): return time.strftime('%H:%M:%S') + '.%03d' % (time.time() % 1 * 1000)
def want(n):
    a, b = data(n)[:65536], data(n)[65536:]
    return [a, b, (int.from_bytes(a, 'big') ^ int.from_bytes(b, 'big')).to_bytes(65536, 'big')]
def show(n, fr, tag):
    for (g, fi), (i, p) in sorted(fr.items()):
        if p.exists():
            raw = p.read_bytes()
            print(f'  {tag} gen {g} slot {fi} member {i} size {len(raw)} payload={"right" if raw[:65536] == want(n)[fi] else "OTHER"}')
        else:
            print(f'  {tag} gen {g} slot {fi} member {i} gone')
def read(n, label):
    r = k.Mount(c, 2 if 2 != down else 1, f'r{T().replace(":", "").replace(".", "")}', env=env)
    try: res = 'equal' if (r.path / f'f{n}').read_bytes() == data(n) else 'WRONG BYTES'
    except OSError as e: res = f'errno {e.errno}'
    r.close()
    print(f'  {T()} read f{n} fresh mount, {label}: {res}', flush=True)
    return res
def status():
    if hasattr(c, 'mgmt'):
        try: return [l for l in c.mgmt('status').stdout.splitlines() if 'egrad' in l]
        except Exception as e: return repr(e)
    o = subprocess.run([str(k.MGMT), 'status', f'127.0.0.1:{c.ports[1]}'], capture_output=True, text=True, timeout=60)
    return [l for l in o.stdout.splitlines() if 'egrad' in l] or o.stdout[-300:] + o.stderr[-300:]
down = 0
odd = []
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
    time.sleep(2)
    w = k.Mount(c, 1, 'w', env=env)
    for n in range(NF):
        before = set(fragments())
        fd = os.open(w.path / f'f{n}', os.O_WRONLY | os.O_CREAT, 0o644)
        assert os.write(fd, data(n)) == 128 * 1024
        t1 = T(); os.fsync(fd); t2 = T(); os.close(fd)
        fr = {key: v for key, v in fragments().items() if key not in before}
        if len(fr) != 3 or len({g for g, _ in fr}) != 1:
            odd.append(n)
            ino = os.stat(w.path / f'f{n}').st_ino
            print(f'f{n} ino {ino}: {len(fr)} files; fsync {t1} -> {t2}', flush=True)
            if len(odd) <= DEEP:
                show(n, fr, T())
                print('  status', status(), flush=True)
                for gen in sorted({g for g, _ in fr}):
                    paths = [p for (g, _), (i, p) in fr.items() if g == gen and p.exists()]
                    for p in paths: p.rename(str(p) + '.aside')
                    read(n, f'gen {gen} ({len(paths)} files) moved aside')
                    for p in paths: Path(str(p) + '.aside').rename(p)
                read(n, 'all members up')
                for s in (1, 2, 3):
                    c.stop(s); down = s
                    read(n, f'member {s} stopped')
                    c.start(s); down = 0
                    time.sleep(10)
                show(n, fr, T() + ' after reads')
                time.sleep(90)
                show(n, fr, T() + ' 90 s idle, mounted')
                print('  status', status(), flush=True)
                inos = f'ino={ino}\\b'
                for log in [w and c.dir / 'w.log'] + [c.dir / f'n{i}.log' for i in (1, 2, 3)]:
                    hit = [l for l in log.read_text(errors='replace').splitlines() if re.search(inos, l) or 'degraded' in l]
                    print(f'  {log.name}: {len(hit)} lines naming the inode or degraded')
                    for l in hit[:40]: print('    ' + l[:260])
    w.close()
    print(f'{T()} unmounted cleanly; {len(odd)} of {NF} files had other than one set: {odd}', flush=True)
    time.sleep(90 if DEEP else 10)
    r = k.Mount(c, 3, 'end', env=env)
    wrong = [n for n in range(NF) if (r.path / f'f{n}').read_bytes() != data(n)]
    r.close()
    total = fragments()
    gens = {}
    for (g, fi) in total: gens.setdefault(g, []).append(fi)
    print(f'{T()} {90 if DEEP else 10} s after unmount: {len(total)} fragment files, {len(gens)} generations for {NF} files; '
          f'generations without 3 slots: {sum(len(v) != 3 for v in gens.values())}')
    print(f'read back: {NF - len(wrong)} of {NF} equal, wrong {wrong}')
    print('status', status())
finally:
    c.stop_all()
    print('kept', c.dir)
