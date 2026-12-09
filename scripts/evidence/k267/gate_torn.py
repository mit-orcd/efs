#!/usr/bin/env python3
"""K267 torn-copy gate: bad copies of every fragment in every root position. Three members, three roots each, 2+1.

  gate_torn.py --probe TREE   scratch trees only, never commit: each member logs `gateget rc=R opens=N` per fragment
                              GET (N: read-only fragment opens). Then `make all tests/faults/efsd` in TREE.
  gate_torn.py                in the probed TREE, run through ../k270/gate_stores.py (STORE_ROOT, TMPDIR).

Every fragment of one 32 MiB file gets, on all three members: the good copy 0, 1 or 2 roots after the writer's, and
torn (half the file), corrupt (payload bytes flipped) or stale (other bytes, matching record) copies in the other two;
then bad copies in all three roots; unreadable copies (chmod 000) with the good one elsewhere; a missing
fragment. Each line: what read() gave, GETs and opens by result, member refusal lines.
EXPECT=new (default): exit 1 on a wrong byte, or if a torn, corrupt or unreadable copy hides a good one.
EXPECT=record: exit 1 on a wrong byte only (the base)."""
import collections, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[3]

if sys.argv[1:2] == ['--probe']:
    p = Path(sys.argv[2]) / 'src/server/store.c'
    s = p.read_text()
    open_at = 'int server_frag_open(const char *path, int flags, mode_t mode)\n{\n'
    call = '    return read_fragment_verified(s, ex, ino, ci, fi, data, len, sum, sum_ok);\n'
    assert s.count(open_at) == 1 and s.count(call) == 1
    s = s.replace(open_at, '__thread int gate_opens;\n' + open_at +
                  '    if ((flags & O_ACCMODE) == O_RDONLY)\n        gate_opens++;\n')
    s = s.replace(call, '    gate_opens = 0;\n'
                  '    int gate_rc = read_fragment_verified(s, ex, ino, ci, fi, data, len, sum, sum_ok);\n'
                  '    fprintf(stderr, "gateget rc=%d opens=%d\\n", gate_rc, gate_opens);\n    return gate_rc;\n')
    p.write_text(s)
    sys.exit(0)

STALE_C = r'''
#include "efs/checksum.h"
#include "efs/frag_record.h"
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv)   /* stale SOURCE DEST: same identity, other payload, matching record */
{
    FILE *in = fopen(argv[1], "rb"), *out;
    fseek(in, 0, SEEK_END);
    long size = ftell(in), payload = size - 4096;
    unsigned char *b = malloc((size_t)size), digest[EFS_HASH_SIZE];
    struct efs_frag_ident id;
    rewind(in);
    if (fread(b, 1, (size_t)size, in) != (size_t)size ||
        efs_frag_record_parse(b + payload, EFS_FRAG_RECORD_BYTES, &id, NULL) || id.payload_len != payload)
        return 1;
    for (long i = 0; i < payload; i++) b[i] ^= 0x5a;
    efs_hash(b, (size_t)payload, digest);
    if (efs_frag_record_encode(&id, digest, b + payload)) return 1;
    out = fopen(argv[2], "wb");
    return !out || fwrite(b, 1, (size_t)size, out) != (size_t)size || fclose(out);
}
'''

sys.path.insert(0, str(HERE / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount  # noqa: E402

work = Path(tempfile.mkdtemp(prefix='k267t-', dir=os.environ.get('TMPDIR')))
(work / 'stale.c').write_text(STALE_C)
subprocess.run(['cc', '-std=c99', '-D_GNU_SOURCE', '-I', str(HERE / 'include'), str(work / 'stale.c'),
                str(HERE / 'libefs.a'), '-pthread', '-libverbs', '-lrdmacm', '-o', str(work / 'stale')], check=True)
wrap = work / 'efsd3'
wrap.write_text('#!/bin/bash\nargs=()\nfor a in "$@"; do\n  if [[ $a == */n[123] ]]; then mkdir -p $a/r0 $a/r1 $a/r2; '
                'a=$a/r0,$a/r1,$a/r2; fi\n  args+=("$a")\ndone\n' + f'exec {k33_daemons.EFSD} "${{args[@]}}"\n')
wrap.chmod(0o755)
k33_daemons.EFSD = wrap

EXPECT = os.environ.get('EXPECT', 'new')
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = Cluster(work, 'c', [1, 2, 3], env)
bad, mounts = [], 0
data = os.urandom(32 << 20)


def root(i, r):
    return Path(os.path.realpath(c.dir / f'n{i}' / f'r{r}'))


def frags(i):
    """{path below a root: the root that holds it} of member i."""
    got = {}
    for r in range(3):
        for d, _, files in os.walk(root(i, r)):
            for f in files:
                if f.count('.') == 2 and f.replace('.', '').isdigit() and 'mdraft' not in d:
                    got[str((Path(d) / f).relative_to(root(i, r)))] = r
    return got


def start():
    c.start(1, quota='4G')
    for i in (2, 3):
        c.start(i, join=1, quota='4G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: up ')


def stop():
    for i in (3, 2, 1):
        c.stop(i)


def mounted(fn):
    global mounts
    mounts += 1
    m = Mount(c, 1, f'm{mounts}')
    try:
        return fn(m.path), m.text()
    finally:
        m.close()


def logs():
    text = ''.join((c.dir / f'n{i}.log').read_text(errors='replace') for i in (1, 2, 3))
    return (collections.Counter(re.findall(r'gateget rc=(-?\d+) opens=(\d+)', text)),
            text.count('I25 get refused fragment'))


def read(path):
    try:
        fd = os.open(path / 'f', os.O_RDONLY)
        try:
            got = b''
            while len(got) < len(data):
                part = os.pread(fd, 1 << 20, len(got))
                if not part:
                    break
                got += part
        finally:
            os.close(fd)
    except OSError as e:
        return f'errno {e.errno}'
    return 'exact' if got == data else 'WRONG'


def check(label, must_be_exact):
    gets, refused = logs()
    got, mount_text = mounted(read)
    gets2, refused2 = logs()
    new = gets2 - gets
    by = ' '.join(f'rc={rc}/opens={n}:{k}' for (rc, n), k in sorted(new.items()))
    print(f'{label}: read {got}; GETs {by}; member refusal lines {refused2 - refused}; '
          f'client "refused fragment" lines {mount_text.count("refused fragment")}', flush=True)
    if got == 'WRONG' or (must_be_exact and EXPECT == 'new' and got != 'exact'):
        bad.append(f'{label}: {got}')


def make(kind, src, dst):
    if kind == 'stale':
        subprocess.run([str(work / 'stale'), str(src), str(dst)], check=True)
        return
    b = bytearray(src.read_bytes())
    if kind == 'torn':
        del b[len(b) // 2:]
    else:
        for k in range(100):
            b[k] ^= 0x33
    dst.write_bytes(bytes(b))


def case(label, plan, must_be_exact, unreadable=None):
    """plan(g) -> {root: 'good' | 'torn' | 'corrupt' | 'stale' | None} for a fragment the writer put in root g."""
    stop()
    for i in (1, 2, 3):
        for rel, g in held[i].items():
            good = originals / f'{i}' / rel
            for r in range(3):
                p = root(i, r) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.unlink(missing_ok=True)
                kind = plan(g)[r]
                if kind == 'good':
                    shutil.copyfile(good, p)
                elif kind:
                    make(kind, good, p)
    start()
    locked = []
    if unreadable:   # the file, not its directory: fragments of all three writer roots share directories
        for i in (1, 2, 3):
            for rel, g in held[i].items():
                p = root(i, unreadable(g)) / rel
                if not p.exists():
                    shutil.copyfile(originals / f'{i}' / rel, p)
                p.chmod(0)
                locked.append(p)
    try:
        check(label, must_be_exact)
    finally:
        for p in locked:
            p.chmod(0o644)

try:
    start()
    c.wait_voters([1, 2, 3], lambda i, s: True)

    def write(path):
        with open(path / 'f', 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    mounted(write)
    stop()
    start()
    check('as written', True)
    held = {i: frags(i) for i in (1, 2, 3)}
    originals = work / 'originals'
    for i in (1, 2, 3):
        for rel, r in held[i].items():
            (originals / f'{i}' / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root(i, r) / rel, originals / f'{i}' / rel)
    print('fragments per member', [len(held[i]) for i in (1, 2, 3)])
    for kind in ('torn', 'corrupt', 'stale'):
        for off in (0, 1, 2):
            case(f'good {off} roots after the writer\'s, {kind} in the other two',
                 lambda g: {r: 'good' if r == (g + off) % 3 else kind for r in range(3)}, kind != 'stale')
        case(f'{kind} in all three roots', lambda g: {r: kind for r in range(3)}, False)
    case('unreadable writer root, good one root up', lambda g: {r: 'good' if r == (g + 1) % 3 else None for r in range(3)},
         True, unreadable=lambda g: g)
    case('unreadable root 0, torn in root 1, good in root 2',
         lambda g: {r: 'good' if r == 2 else 'torn' if r == 1 else None for r in range(3)}, True, unreadable=lambda g: 0)
    case('unreadable root 0, torn in the other two', lambda g: {0: None, 1: 'torn', 2: 'torn'}, False,
         unreadable=lambda g: 0)
    case('unreadable root 0, no copy elsewhere', lambda g: {0: None, 1: None, 2: None}, False, unreadable=lambda g: 0)
    case('no copy in any root', lambda g: {0: None, 1: None, 2: None}, False)
    case('copies restored', lambda g: {r: 'good' if r == g else None for r in range(3)}, True)
finally:
    c.stop_all()
    for i in (1, 2, 3):
        shutil.rmtree(os.path.realpath(c.dir / f'n{i}'), ignore_errors=True)
    shutil.rmtree(work / 'originals', ignore_errors=True)
for x in bad:
    print('BAD', x)
print('RESULT', 'FAIL' if bad else 'PASS', f'(EXPECT={EXPECT})')
sys.exit(1 if bad else 0)
