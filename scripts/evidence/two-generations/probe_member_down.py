#!/usr/bin/env python3
# probe_member_down.py FILES JUDGE, run like probe.py: write FILES files until JUDGE of them leave two sets right after
# fsync(). For each: hard-link the fragment files at once, wait for the server to remove one set, then put it back from
# the links and read from fresh mounts with no member and each member down, with each set moved aside in turn.
import hashlib, os, sys, tempfile, time, re, subprocess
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
judged = 0
def origs():
    return {key: v for key, v in fragments().items()}
def mread(n, label):
    r = k.Mount(c, 2 if down != 2 else 1, f'r{time.time_ns()}', env=env)
    try: res = 'equal' if (r.path / f'f{n}').read_bytes() == data(n) else 'WRONG BYTES'
    except OSError as e: res = f'errno {e.errno}'
    r.close()
    print(f'  {T()} read f{n}, member {down or "none"} down, {label}: {res}', flush=True)
    return res
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
    time.sleep(2)
    w = k.Mount(c, 1, 'w', env=env)
    keep = c.dir / 'keep'; keep.mkdir()
    seen_any = 0
    for n in range(int(sys.argv[1])):
        if judged >= int(sys.argv[2]): break
        fd = os.open(w.path / f'f{n}', os.O_WRONLY | os.O_CREAT, 0o644)
        ino = os.fstat(fd).st_ino
        d20 = '%020d' % ino
        dirs = [(i, str((c.dir / f'n{i}').resolve()) + '/data/exports/1/' + '/'.join(d20[j:j+4] for j in range(0, 20, 4)) + '/0') for i in (1, 2, 3)]
        assert os.write(fd, data(n)) == 128 * 1024
        os.fsync(fd)
        fr, links = {}, {}
        for i, d in dirs:                     # each file is linked as it is seen: the other set is removed within ms
            try: names = os.listdir(d)
            except FileNotFoundError: continue
            for name in names:
                if not name.startswith('0.'): continue
                _, fi, gen = name.split('.')
                key, p = (gen, int(fi)), Path(d, name)
                fr[key] = (i, p)
                try: os.link(p, keep / f'{n}.{gen}.{fi}'); links[key] = p
                except OSError as e: print(f'  f{n}: gone before the link: {key}', flush=True)
        seen_any += bool(fr)
        t = T(); os.close(fd)
        if len({g for g, _ in fr}) < 2: continue
        rec = [l for l in (c.dir / 'w.log').read_text(errors='replace').splitlines() if f'put-record obj=' in l and f'ino={ino} ' in l]
        named = str(int(re.search(r'put-record obj=([0-9a-f]+)', rec[-1]).group(1), 16)) if rec else None
        gens = sorted({g for g, _ in fr})
        print(f'f{n} ino {ino}: at {t}, right after fsync()=0:', {('NAMED ' if g == named else 'other ') + g: sorted(f'slot{fi}@n{i}' for (gg, fi), (i, p) in fr.items() if gg == g) for g in gens}, flush=True)
        for d in (0.1, 0.5, 2):
            time.sleep(d)
            now = [(name.split('.')[2], name) for i, dd in dirs if os.path.isdir(dd) for name in os.listdir(dd) if name.startswith('0.')]
            print(f'  +{d}s files per gen:', {g: sum(1 for key in now if key[0] == g) for g in gens})
        end = time.time() + 90
        while time.time() < end and len({key[0] for key, p in links.items() if p.exists()} ) > 1: time.sleep(1)
        left = {g: sum(p.exists() for key, p in links.items() if key[0] == g) for g in gens}
        print(f'  {T()} left by the server itself: {left}; named gen kept whole: {left.get(named) == 3}', flush=True)
        def restore():
            for key, p in links.items():
                if not p.exists(): os.link(keep / f'{n}.{key[0]}.{key[1]}', p)
        results = []
        for s_ in (0, 1, 2, 3):
            if s_: c.stop(s_); down = s_
            restore()
            results.append(('as-is', mread(n, 'both sets there')))
            for g in gens:
                restore()
                ps = [p for key, p in links.items() if key[0] == g]
                for p in ps: p.rename(str(p) + '.aside')
                tag = 'named' if g == named else 'other'
                results.append((tag, mread(n, f'{tag} gen {g} aside ({len(ps)} files)')))
                for p in ps: Path(str(p) + '.aside').rename(p)
            if s_: c.start(s_); down = 0; time.sleep(10)
        for key, p in links.items():          # put back what the server itself had removed
            if not left[key[0]] and p.exists(): p.unlink()
        ok = named in gens and left.get(named) == 3 and all((res == 'equal') if tag != 'named' else res.startswith('errno') for tag, res in results)
        judged += 1
        print(f'JUDGED f{n}: {"RIGHT" if ok else "NOT RIGHT"} ({judged})', flush=True)
        if not ok: break
    w.close()
    print(f'summary: judged {judged} of {n + 1} files (fragments seen at once for {seen_any})')
finally:
    c.stop_all()
    print('kept', c.dir)
