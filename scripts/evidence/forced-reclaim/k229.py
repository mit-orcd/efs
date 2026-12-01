#!/usr/bin/env python3
"""K229: a member whose reclaim journal is damaged and whose rebuild does not finish its work. What stays?

  k229.py run <tree> <out> <cell> <runs>    cell complete | stop | kill | alone
  k229.py report <out> ...

<tree> is a copy patched with `run.py patch` and built: efsd is the fault-hook build (copied over efsd), efsd.product
the unmodified daemon. Only the preparation uses the patched daemon (member 1's reclaim deleters held by a marker file);
every start from the damaged one on is efsd.product.

One run, fresh three-member cluster, victim member 1, 1 MiB files: 4 kept, 2 to be overwritten, and files to be
unlinked in three kinds (4 of each; 2 in cell alone): plain (created and unlinked in the root), renamed (renamed into
a subdirectory first, unlinked there), linked (hard-linked into a subdirectory first, both names unlinked).
With member 1's deleters held, overwrite and unlink, so only its journal still holds those records. Stop all three and
flip one byte of the newest journal segment's header. Then, by cell:
  complete  all three start; the rebuild runs to its end
  stop      member 1 starts alone (its rebuild cannot judge any file); SIGTERM; all three start
  kill      the same with SIGKILL
  alone     member 1 starts alone and is left until it logs `recovery complete`; then the other two start
Then, each looked at: 120 s; an ordinary restart; a SIGKILL restart (K36 recovery); reads of every living file with
member 2, then 3, down; eight new files; a second damaged journal rebuilt with all members up; unlink of every file.
EFS_EVIDENCE_PORTS=lo-hi required; stores are deleted with EFS_RUN_RM. Linux, FUSE.
"""
import hashlib, json, os, re, signal, sys, time
from pathlib import Path

import run as base
from run import cs, w

KEPT, OVER = ['k%d' % n for n in range(4)], ['o%d' % n for n in range(2)]
KINDS = ('plain', 'renamed', 'linked')
VICTIM, WATCH, QUOTA = 1, 120, '8G'
FRAG = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')
K = None


def triple(rel):
    """(inode, chunk, generation) of data/exports/<export>/<5 x 4 digits>/<chunk >> 10>/<chunk>.<fragment>.<gen>."""
    p = rel.split('/')
    m = FRAG.match(p[-1])
    return int(''.join(p[3:8])), int(m.group(1)), int(m.group(3))


def files(store):
    """{path in the store: (triple, sha256, size)} for every fragment file."""
    out = {}
    for top, _, names in os.walk(store / 'data' / 'exports'):
        for n in names:
            if FRAG.match(n):
                p = Path(top) / n
                try:
                    data = p.read_bytes()
                except FileNotFoundError:
                    continue
                rel = str(p.relative_to(store))
                out[rel] = (triple(rel), hashlib.sha256(data).hexdigest(), len(data))
    return out


def classify(have, sets):
    """Counts of one member's fragment files against the sets taken before the damage."""
    got = {'living': 0, 'old': 0, 'dead': 0, 'other': 0, 'old_bytes': 0, 'dead_bytes': 0}
    for t, _, size in have.values():
        kind = next((k for k in ('living', 'old', 'dead') if t in sets[k]), 'other')
        got[kind] += 1
        if kind in ('old', 'dead'):
            got[kind + '_bytes'] += size
    return got


class Run:
    def __init__(self, c, tree, res):
        self.c, self.tree, self.res = c, tree, res
        self.hold = c.dir / 'hold-1'
        self.sets = None
        self.kinds = {}
        self.mount = None
        self.mounts = 0

    def start(self, i, held=False):
        K.EFSD = self.tree / ('efsd' if held else 'efsd.product')
        self.c.start(i, join=None if i == 1 else 1, quota=QUOTA,
                     extra_env={'EFS_FACTS_HOLD': str(self.hold)} if held else None)

    def up(self):
        cs.all_answer(K, self.c)
        self.c.wait_voters((1, 2, 3), w.VOTERS)

    def remount(self, node=2):
        self.unmount()
        self.mounts += 1
        self.mount = K.Mount(self.c, node, 'mnt%d-%d' % (self.res['n'], self.mounts))
        return self.mount.path

    def unmount(self):
        if self.mount:
            self.mount.close()
            self.mount = None

    def log(self, i=VICTIM):
        return w.last_start(self.c, i)

    def said(self):
        return [x[-220:] for x in self.log().splitlines()
                if re.search(r'reclaim: |recovery: (started|fragments|verified|rebuild complete)|storage-inventory', x)]

    def snap(self, label, t0):
        s = base.sample(self.c, self.mount.path, [1, 2, 3], t0)
        v = os.statvfs(self.mount.path)
        s['free_bytes'] = v.f_bfree * v.f_frsize
        have = {i: files(self.c.dir / ('n%d' % i)) for i in (1, 2, 3)}
        if self.sets:
            s['members'] = {i: classify(have[i], self.sets) for i in (1, 2, 3)}
            held = {t[0] for t, _, _ in have[1].values()}
            s['dead_left'] = {k: '%d of %d' % (sum(1 for i, x in self.kinds.items() if x == k and i in held),
                                               sum(1 for x in self.kinds.values() if x == k)) for k in KINDS}
            s['living_missing_or_changed'] = sorted(
                p for p, d in self.sets['manifest'].items() if p not in have[1] or have[1][p][1] != d)
        s['label'] = label
        self.res['snaps'].append(s)
        return s

    def damage(self, what):
        store = self.c.dir / 'n1'
        p = sorted((store / 'meta/gc-journal').glob('*.seg'))[-1] if what == 'segment' else store / '.efs-reclaim-state'
        data = bytearray(p.read_bytes())
        data[20] ^= 0xff
        p.write_bytes(bytes(data))
        return str(p.relative_to(store))

    def failed_and_unfinished(self):
        text = self.log()
        assert 'journal verification FAILED' in text, 'the damage was not noticed:\n' + text[-2000:]
        assert 'recovery complete' not in text, 'the rebuild had already ended:\n' + text[-2000:]

    def rebuilt(self, deadline):
        def seen():
            text = self.log()
            if 'reclaim: recovery complete' not in text:
                return None
            at = {k: w.stamp(x) for x in text.splitlines() if w.TS.search(x)
                  for k, p in (('failed', 'verification FAILED'), ('done', 'recovery complete')) if p in x}
            return {'seconds': round(at['done'] - at['failed'], 1) if len(at) == 2 else None,
                    'fenced': int(re.search(r'recovery complete, (\d+) dead', text).group(1))}
        return base.until('reclaim: recovery complete', deadline, seen)

    def settle(self, seconds, label, t0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.snap(label, t0)
            time.sleep(min(10, max(0.0, end - time.monotonic())))  # the interval between two looks
        return self.snap(label + ' end', t0)


def one(r, cell):
    res, c, seed = r.res, r.c, r.res['seed']
    t0 = time.monotonic()
    mnt = r.remount()
    doomed = {k: ['%s%d' % (k[0], n) for n in range(2 if cell == 'alone' else 4)] for k in KINDS}
    every = KEPT + OVER + [n for k in KINDS for n in doomed[k]]
    for n in every:
        base.write(mnt / n, base.content(seed, n))
    ino = {n: os.stat(mnt / n).st_ino for n in every}
    res['inodes'] = ino
    gone = list(doomed['plain'])
    for i, (a, b) in enumerate(zip(doomed['renamed'], doomed['linked'])):
        sub = 'sub%d' % i
        os.mkdir(mnt / sub)
        os.rename(mnt / a, mnt / sub / a)
        os.link(mnt / b, mnt / sub / b)
        gone += [sub + '/' + a, b, sub + '/' + b]
    r.kinds = {ino[n]: k for k in KINDS for n in doomed[k]}

    def quiet(pred, what):
        seen = []

        def look():
            s = base.sample(c, mnt, [1, 2, 3], t0)
            key = (json.dumps(s['fragments']), json.dumps([s['gc'][i].get('journal_records') for i in (1, 2, 3)]))
            seen.append((key, pred(s)))
            return s if len(seen) > 9 and all(x == (key, True) for x in seen[-10:]) else None
        return base.until(what, 300, look)
    quiet(base.drained, 'a quiet cluster after the writes')
    first = files(c.dir / 'n1')
    r.hold.touch()
    for n in OVER:
        base.write(mnt / n, base.content(seed, n, 1), 0)
    for n in gone:
        os.unlink(mnt / n)
    quiet(lambda s: s['gc'][1].get('journal_records', 0) >= len(r.kinds) + len(OVER) and
          all(s['gc'][i].get('journal_records') == 0 for i in (2, 3)), 'records pending on member 1 only')
    second = files(c.dir / 'n1')
    dead = set(r.kinds)
    over = {ino[n] for n in OVER}
    r.sets = {'dead': {t for t, _, _ in first.values() if t[0] in dead},
              'old': {t for t, _, _ in first.values() if t[0] in over}}
    r.sets['living'] = {t for t, _, _ in second.values()} - r.sets['dead'] - r.sets['old']
    r.sets['manifest'] = {p: d for p, (t, d, _) in second.items() if t in r.sets['living']}
    res['sets'] = {k: len(v) for k, v in r.sets.items()}
    assert res['sets']['dead'] and res['sets']['old'] and res['sets']['living'] >= len(KEPT) + len(OVER), res['sets']
    expect = {n: hashlib.sha256(base.content(seed, n, int(n in OVER))).hexdigest() for n in KEPT + OVER}
    res['journal_before'] = base.look(c, 1)['journal']
    r.snap('prepared', t0)
    r.unmount()
    res['stops_before_damage'] = [cs.shut(c, i) for i in (1, 2, 3)]
    r.hold.unlink()
    res['damaged'] = r.damage('segment')

    if cell == 'complete':
        for i in (1, 2, 3):
            r.start(i)
        r.up()
        res['rebuild'] = r.rebuilt(300)
    else:
        r.start(1)
        base.until('member 1 answers', 60, lambda: True if K.mgmt(c.env, 'gc-status', c.ep(1))[0] == 0 else None)
        res['alone_gc'] = base.parse_gc(K.mgmt(c.env, 'gc-status', c.ep(1))[1])
        if cell == 'alone':
            res['rebuild'] = r.rebuilt(3600)
        else:
            r.failed_and_unfinished()
            if cell == 'stop':
                res['stop'] = cs.shut(c, 1)
            else:
                c.stop(1, signal.SIGKILL)
            assert 'recovery complete' not in r.log()
        res['first_start_said'] = r.said()
        for i in (1, 2, 3):
            if not c.alive(i):
                r.start(i)
        r.up()
    t0 = time.monotonic()
    mnt = r.remount()
    if cell == 'kill':
        base.until('K36 recovery after the kill', 300,
                   lambda: True if 'recovery: rebuild complete' in r.log() else None)
    r.settle(WATCH, 'after', t0)
    res['next_start_said'] = r.said()
    res['read_after'] = base.read_all(mnt, expect)

    cs.shut(c, 1)
    r.start(1)
    r.up()
    r.settle(30, 'ordinary restart', t0)
    res['ordinary_said'] = r.said()
    c.stop(1, signal.SIGKILL)
    r.start(1)
    r.up()
    base.until('K36 recovery after the kill', 300, lambda: True if 'recovery: rebuild complete' in r.log() else None)
    r.settle(30, 'sigkill restart', t0)
    res['sigkill_said'] = r.said()

    res['reads_down'] = {}
    for down in (2, 3):
        r.unmount()
        cs.shut(c, down)
        other = r.remount(5 - down)
        res['reads_down'][down] = {'files': len(expect), 'bad': base.read_all(other, expect)}
        r.unmount()
        r.start(down)
        r.up()
    mnt = r.remount()
    new = ['n%d' % n for n in range(8)]
    for n in new:
        base.write(mnt / n, base.content(seed, n))
        expect[n] = hashlib.sha256(base.content(seed, n)).hexdigest()
    got = {n: os.stat(mnt / n).st_ino for n in new}
    res['new_inodes'] = {'inodes': got, 'reused': sorted(set(got.values()) & set(ino.values()))}
    mnt = r.remount()
    res['read_new'] = base.read_all(mnt, expect)

    r.unmount()
    cs.shut(c, 1)
    res['damaged_again'] = r.damage('state')
    r.start(1)
    r.up()
    res['rebuild_again'] = r.rebuilt(300)
    mnt = r.remount()
    r.settle(30, 'second rebuild', t0)
    res['read_again'] = base.read_all(mnt, expect)

    for n in expect:
        os.unlink(mnt / n)
    base.until('members 2 and 3 hold nothing', 300, lambda: True if all(
        not files(c.dir / ('n%d' % i)) for i in (2, 3)) else None)
    r.settle(30, 'all unlinked', t0)


def line(cell, res):
    if res['verdict'] != 'RUN':
        return '%s run %d NOTRUN %s' % (cell, res['n'], res.get('error', '')[-600:])
    out = ['%s run %d: records before damage %s, files on member 1 %s, rebuild %s' % (
        cell, res['n'], res['journal_before'], res['sets'], res.get('rebuild'))]
    for s in res['snaps']:
        if not (s['label'].endswith(' end') or s['label'] == 'prepared'):
            continue
        out.append('    dead inodes with files on member 1: %s' % s['dead_left'])
        out.append('  %-22s m1 %s | m2 files %d m3 files %d | used %s | statvfs free %d | m1 gc %s | missing %d' % (
            s['label'], {k: v for k, v in s['members'][1].items() if v},
            sum(s['members'][i][k] for i in (2,) for k in ('living', 'old', 'dead', 'other')),
            sum(s['members'][i][k] for i in (3,) for k in ('living', 'old', 'dead', 'other')),
            list(s['status'].get('used', {}).values()), s['free_bytes'],
            {k: v for k, v in s['gc'][1].items() if k in ('reclaim_state', 'journal_records', 'reclaim_pending_bytes')},
            len(s['living_missing_or_changed'])))
    out.append('  reads: after %d bad; down %s; new files %d bad, inode numbers reused %d; after 2nd rebuild %d bad' % (
        len(res['read_after']), {k: '%d of %d bad' % (len(v['bad']), v['files']) for k, v in res['reads_down'].items()},
        len(res['read_new']), len(res['new_inodes']['reused']), len(res['read_again'])))
    out.append('  second rebuild %s; stop inside the first %s' % (res['rebuild_again'], res.get('stop')))
    return '\n'.join(out)


# JSON turns integer keys into strings; line() sees both the live result and a reloaded one
def reload(text):
    return json.loads(text, object_hook=lambda d: {int(k) if k.isdigit() else k: v for k, v in d.items()})


def selftest():
    t = triple('data/exports/1/0000/0000/0000/0001/0007/0/3.1.99')
    assert t == (10007, 3, 99), t
    sets = {'living': {t}, 'old': {(1, 0, 1)}, 'dead': set()}
    got = classify({'a': (t, '', 5), 'b': ((1, 0, 1), '', 7), 'c': ((2, 0, 2), '', 9)}, sets)
    assert (got['living'], got['old'], got['other'], got['old_bytes']) == (1, 1, 1, 7), got


def main():
    global K
    selftest()
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == 'report':
        for a in args:
            got = reload((Path(a) / 'result.json').read_text())
            for res in got['runs']:
                print(line(got['cell'], res))
        return
    assert mode == 'run' and 'EFS_EVIDENCE_PORTS' in os.environ
    tree, out, cell, runs = Path(args[0]).resolve(), Path(args[1]).resolve(), args[2], int(args[3])
    assert cell in ('complete', 'stop', 'kill', 'alone')
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as K
    base.K = K
    assert K.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_FACTS_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    result = {'cell': cell, 'runs': []}
    for n in range(1, runs + 1):
        res = {'n': n, 'verdict': 'NOTRUN', 'seed': os.urandom(8).hex(), 'snaps': []}
        result['runs'].append(res)
        K.EFSD = tree / 'efsd.product'
        work, c = w.cluster(K, tree, env, QUOTA)
        r = Run(c, tree, res)
        try:
            cs.shut(c, VICTIM)
            r.start(VICTIM, held=True)
            r.up()
            one(r, cell)
            res['verdict'] = 'RUN'
        except Exception as e:
            res['error'] = repr(e)[-3000:]
        finally:
            r.unmount()
            w.finish(c, work, out)
        (out / 'result.json').write_text(json.dumps(result, indent=1, default=sorted))
        print(line(cell, reload(json.dumps(res, default=sorted))), flush=True)
    print('DONE', sum(x['verdict'] == 'RUN' for x in result['runs']), 'of', runs, 'runs completed', flush=True)


if __name__ == '__main__':
    main()
