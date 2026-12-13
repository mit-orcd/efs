#!/usr/bin/env python3
"""K018 gate load (test code): overwrite, truncate and delete from two mounts of one cluster, with a manifest.

    k018_load.py MOUNT_A MOUNT_B MANIFEST SEED OPS FOLDS.json EFS_MGMT HOST:PORT[,HOST:PORT...]

MANIFEST is a new file on this host's local disk (not on EFS). Each line is fsynced:
    I <name> <length> <sha256>   before the operation: what the file will hold ('-' '-' for a delete)
    F <name> <length> <sha256>   after it: what it holds
    D <name>                     after it: deleted
A cut run therefore leaves at most one name in doubt. One operation at a time; any errno ends the run with
status 1 and names the call. Files stay between 64 KiB and 768 KiB (never packed). Fold files get the two-peer
adjacent 4 KiB writes of tests/live/gc_reclamation.py and are kept to the end; at least one fold must be seen
through raft-getchunks.
"""
import hashlib, json, os, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import b_checks as b  # noqa: E402

K = 1024
CHUNK, LOW, HIGH = 128 * K, 64 * K, 768 * K
FOLD_FILES, FOLD_WRITES = 4, 20


def line(name, data):
    return f'{name} {len(data)} {hashlib.sha256(data).hexdigest()}'


class Load:
    def __init__(self, mounts, manifest, seed):
        self.dirs = [os.path.join(m, 'k018') for m in mounts]
        self.man = open(manifest, 'x')
        self.rng = random.Random(seed)
        self.files = {}   # name -> bytearray, live files only
        self.serial = 0
        self.ops = {}
        os.mkdir(self.dirs[0])

    def note(self, text):
        self.man.write(text + '\n')
        self.man.flush()
        os.fsync(self.man.fileno())

    def path(self, mount, name):
        return os.path.join(self.dirs[mount], name)

    def count(self, op):
        self.ops[op] = self.ops.get(op, 0) + 1

    def change(self, op, mount, name, new, call, flags=os.O_RDWR):
        """Intent, syscalls + fsync + close, result."""
        self.note(f'I k018/{line(name, new)}')
        try:
            fd = os.open(self.path(mount, name), flags, 0o600)
            try:
                call(fd)
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError as e:
            sys.exit(f'ERRNO op={op} mount={mount} path={self.path(mount, name)} errno={e.errno} {e}')
        self.files[name] = new
        self.note(f'F k018/{line(name, new)}')
        self.count(op)

    def put(self, fd, data, off):
        n = os.pwrite(fd, data, off)
        assert n == len(data), f'short write {n} of {len(data)} at {off}'

    def create(self, mount, stem):
        self.serial += 1
        name = f'{stem}-{self.serial}'
        data = self.rng.randbytes(self.rng.randrange(LOW, HIGH + 1))
        self.change('create', mount, name, bytearray(data), lambda fd: self.put(fd, data, 0),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY)

    def step(self, mount, name):
        rng, old = self.rng, self.files[name]
        size = len(old)
        op = rng.choice(('whole', 'partial', 'partial', 'shrink', 'grow', 'delete'))
        if op == 'whole' and size < CHUNK:
            op = 'partial'
        if (op == 'shrink' and size == LOW) or (op == 'grow' and size == HIGH):
            op = 'partial'
        new = bytearray(old)
        if op in ('whole', 'partial'):
            if op == 'whole':
                off, n = CHUNK * rng.randrange(size // CHUNK), CHUNK
            else:
                off = rng.randrange(size)
                n = rng.randrange(1, min(CHUNK, size - off) + 1)
            data = rng.randbytes(n)
            new[off:off + n] = data
            self.change(op, mount, name, new, lambda fd: self.put(fd, data, off))
        elif op == 'shrink':
            to = rng.randrange(LOW, size)
            del new[to:]
            self.change(op, mount, name, new, lambda fd: os.ftruncate(fd, to))
        elif op == 'grow':
            to = rng.randrange(size + 1, HIGH + 1)
            data = rng.randbytes(to - size)
            new += data

            def grow(fd):   # truncate up, then write the whole extension
                os.ftruncate(fd, to)
                os.fsync(fd)
                self.put(fd, data, size)
            self.change(op, mount, name, new, grow)
        else:
            self.note(f'I k018/{name} - -')
            try:
                os.unlink(self.path(mount, name))
                fd = os.open(self.dirs[mount], os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError as e:
                sys.exit(f'ERRNO op=delete mount={mount} path={self.path(mount, name)} errno={e.errno} {e}')
            del self.files[name]
            self.note(f'D k018/{name}')
            self.count('delete')

    def fold(self, k, cluster, eps):
        """Both mounts keep the file open and write adjacent 4 KiB ranges in turn until the span chain folds."""
        name = f'fold-{k}'
        base = bytearray(self.rng.randbytes(CHUNK))
        self.change('create', 0, name, base, lambda fd: self.put(fd, bytes(base), 0),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            fds = [os.open(self.path(m, name), os.O_RDWR) for m in (0, 1)]
            ino = os.fstat(fds[0]).st_ino

            def state():
                rows = [r for r in cluster.chunks(ino, eps) if r['ci'] == 0]
                assert len(rows) == 1, rows
                spans = [s['len'] for s in rows[0]['span']]
                return dict(base_gen=rows[0]['base_gen'], obj_gen=rows[0]['obj_gen'],
                            live=sum(x > 0 for x in spans), tombstones=sum(x == 0 for x in spans))
            states = [state()]
            for i in range(FOLD_WRITES):
                off, data = (i % 2) * 4096, self.rng.randbytes(4096)
                new = bytearray(self.files[name])
                new[off:off + 4096] = data
                self.note(f'I k018/{line(name, new)}')
                self.put(fds[i % 2], data, off)
                os.fsync(fds[i % 2])
                self.files[name] = new
                self.note(f'F k018/{line(name, new)}')
                self.count('fold-write')
                states.append(state())
            for fd in fds:
                os.close(fd)
        except OSError as e:
            sys.exit(f'ERRNO op=fold path=k018/{name} errno={e.errno} {e}')
        seen = [(a, z) for a, z in zip(states, states[1:])
                if z['obj_gen'] != a['obj_gen'] and z['live'] < a['live']]
        return dict(name=f'k018/{name}', ino=ino, ci=0, folds=len(seen), transitions=seen, states=states)


def main():
    if len(sys.argv) != 9:
        sys.exit(__doc__)
    a, z, manifest, seed, ops, out, mgmt, eps = sys.argv[1:]
    seed, ops, eps = int(seed), int(ops), eps.split(',')
    cluster = b.Cluster(mgmt, eps[0])
    print(f'seed={seed} ops={ops}', flush=True)
    w = Load([a, z], manifest, seed)
    stems = ('shared', 'own-a', 'own-b')
    for stem in stems:
        for _ in range(4):
            w.create({'own-b': 1}.get(stem, 0), stem)
    folds = []
    for i in range(ops):
        if i % max(1, ops // FOLD_FILES) == 0 and len(folds) < FOLD_FILES:
            folds.append(w.fold(len(folds), cluster, eps))
        mount = w.rng.randrange(2)
        stem = w.rng.choice(('shared', 'own-a' if mount == 0 else 'own-b'))
        mine = sorted(n for n in w.files if n.startswith(stem + '-'))
        if len(mine) < 4:
            w.create(mount, stem)
        else:
            w.step(mount, w.rng.choice(mine))
    deleted = w.ops.get('delete', 0)
    Path(out).write_text(json.dumps(folds, indent=1))
    total = sum(f['folds'] for f in folds)
    print(f'load: ops={dict(sorted(w.ops.items()))} live={len(w.files)} live_bytes={sum(map(len, w.files.values()))} '
          f'folds_seen={total}')
    for f in folds:
        print(f'fold: {f["name"]} ino={f["ino"]} ci=0 folds={f["folds"]} states={len(f["states"])}')
    missing = [x for x in ('create', 'whole', 'partial', 'shrink', 'grow') if not w.ops.get(x)]
    if missing or not deleted or not total:
        sys.exit(f'load incomplete: never ran {missing}, deletes={deleted}, folds={total}')


if __name__ == '__main__':
    main()
