#!/usr/bin/env python3
"""K267 merge gate: reads with uneven store roots and with duplicate fragments. Three members, three roots each, 2+1.

  gate_roots.py --probe TREE   scratch trees only, never commit: count home-root hits and misses of the fragment read
                               (a tree that has the home probe) and let GATE_EXCLUDE_ROOT=<n> drop one root from the
                               writer's candidates. Then `make all tests/faults/efsd` in TREE.
  gate_roots.py                in the probed TREE (STORE_ROOT/TMPDIR as for ../k270/gate_stores.py, run through it).

1. Root 0 excluded from writes: every byte read back, before and after the exclusion is lifted.
2. A second copy of a fragment with other bytes under the same name and a record that matches those bytes (the member
   cannot refuse it): "stale at home" moves the good copy one root up, "good at home" leaves it, on one member or all
   three. read() must give the written bytes or an errno, never the other bytes.
Exit 1 on a wrong byte, or on an errno where only one member has duplicates."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[3]

if sys.argv[1:2] == ['--probe']:
    def edit(f, old, new, need=True):
        p = Path(sys.argv[2]) / f
        s = p.read_text()
        if old not in s and not need:
            return
        assert s.count(old) == 1, old
        p.write_text(s.replace(old, new))
    edit('src/server/writer.c', '    if (nc <= 1)\n        return cand[0];\n',
         '    const char *gate_x = getenv("GATE_EXCLUDE_ROOT");\n    if (gate_x) {\n        uint32_t m = 0;\n'
         '        for (uint32_t i = 0; i < nc; i++)\n            if (cand[i] != (uint32_t)atoi(gate_x))\n'
         '                cand[m++] = cand[i];\n        nc = m;\n    }\n    if (nc <= 1)\n        return cand[0];\n')
    edit('src/server/store.c', '                if (!k) {\n',
         '                if (!k)\n                    fprintf(stderr, "gateprobe %s\\n", rc == EFS_OK ? "hit" : "miss");\n'
         '                if (!k) {\n', need=False)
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

work = Path(tempfile.mkdtemp(prefix='k267r-', dir=os.environ.get('TMPDIR')))
(work / 'stale.c').write_text(STALE_C)
subprocess.run(['cc', '-std=c99', '-D_GNU_SOURCE', '-I', str(HERE / 'include'), str(work / 'stale.c'),
                str(HERE / 'libefs.a'), '-pthread', '-libverbs', '-lrdmacm', '-o', str(work / 'stale')], check=True)
wrap = work / 'efsd3'
wrap.write_text('#!/bin/bash\nargs=()\nfor a in "$@"; do\n  if [[ $a == */n[123] ]]; then mkdir -p $a/r0 $a/r1 $a/r2; '
                'a=$a/r0,$a/r1,$a/r2; fi\n  args+=("$a")\ndone\n' + f'exec {k33_daemons.EFSD} "${{args[@]}}"\n')
wrap.chmod(0o755)
k33_daemons.EFSD = wrap

env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = Cluster(work, 'c', [1, 2, 3], env)
bad, mounts = [], 0
data = {name: os.urandom(32 << 20) for name in ('f1', 'f2')}


def frags(i):
    """{(root, path below the root): path} of member i."""
    got = {}
    for r in range(3):
        base = c.dir / f'n{i}' / f'r{r}'
        for d, _, files in os.walk(os.path.realpath(base)):
            for f in files:
                p = Path(d) / f
                if f.count('.') == 2 and f.replace('.', '').isdigit() and 'mdraft' not in d:
                    got[r, str(p.relative_to(os.path.realpath(base)))] = p
    return got


def start(**extra):
    c.start(1, extra_env=extra, quota='4G')
    for i in (2, 3):
        c.start(i, join=1, extra_env=extra, quota='4G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: up ')


def restart(**extra):
    for i in (3, 2, 1):
        c.stop(i)
    start(**extra)


def mounted(fn):
    global mounts
    mounts += 1
    m = Mount(c, 1, f'm{mounts}')
    try:
        return fn(m.path)
    finally:
        m.close()


def probes():
    text = ''.join((c.dir / f'n{i}.log').read_text(errors='replace') for i in (1, 2, 3))
    return text.count('gateprobe hit'), text.count('gateprobe miss')


def write(name):
    def go(path):
        with open(path / name, 'wb') as f:
            f.write(data[name])
            f.flush()
            os.fsync(f.fileno())
    mounted(go)


def read(name):
    """'exact', 'errno N' or 'WRONG'."""
    def go(path):
        try:
            fd = os.open(path / name, os.O_RDONLY)
            try:
                got = b''
                while len(got) < len(data[name]):
                    part = os.pread(fd, 1 << 20, len(got))
                    if not part:
                        break
                    got += part
            finally:
                os.close(fd)
        except OSError as e:
            return f'errno {e.errno}'
        return 'exact' if got == data[name] else 'WRONG'
    return mounted(go)


def check(label, name, errno_allowed=False):
    before = probes()
    got = read(name)
    after = probes()
    per_root = [sum(1 for i in (1, 2, 3) for r, _ in frags(i) if r == n) for n in range(3)]
    print(f'{label}: read {name} {got}; home probe hit={after[0] - before[0]} miss={after[1] - before[1]}; '
          f'fragment files per root {per_root}', flush=True)
    if got == 'WRONG' or (got != 'exact' and not errno_allowed):
        bad.append(f'{label}: {got}')


try:
    start(GATE_EXCLUDE_ROOT='0')
    c.wait_voters([1, 2, 3], lambda i, s: True)
    write('f1')
    restart(GATE_EXCLUDE_ROOT='0')
    check('root 0 excluded', 'f1')
    restart()
    check('exclusion lifted', 'f1')
    old = {i: set(frags(i)) for i in (1, 2, 3)}
    write('f2')
    restart()
    check('even roots', 'f2')
    new = {i: {k: p for k, p in frags(i).items() if k not in old[i]} for i in (1, 2, 3)}
    for members in ((1,), (1, 2, 3)):
        for how in ('stale at home', 'good at home'):
            for i in (3, 2, 1):
                c.stop(i)
            planted, moved = [], []
            for i in members:
                for (r, rel), p in new[i].items():
                    root = lambda x: Path(os.path.realpath(c.dir / f'n{i}' / f'r{x}')) / rel
                    others = [(r + 1) % 3, (r + 2) % 3]
                    for x in others:
                        root(x).parent.mkdir(parents=True, exist_ok=True)
                    if how == 'stale at home':
                        os.rename(p, root(others[0]))
                        moved.append((root(others[0]), p))
                        subprocess.run([str(work / 'stale'), str(root(others[0])), str(p)], check=True)
                        planted.append(p)
                    else:
                        for x in others:
                            subprocess.run([str(work / 'stale'), str(p), str(root(x))], check=True)
                            planted.append(root(x))
            start()
            check(f'{how}, member(s) {members}, {len(planted)} other-byte copies', 'f2', errno_allowed=len(members) > 1)
            for i in (3, 2, 1):
                c.stop(i)
            for p in planted:
                p.unlink()
            for src, dst in moved:
                os.rename(src, dst)
            start()
    check('copies removed', 'f2')
finally:
    c.stop_all()
    for i in (1, 2, 3):
        shutil.rmtree(os.path.realpath(c.dir / f'n{i}'), ignore_errors=True)
print('work', work)
for x in bad:
    print('BAD', x)
print('RESULT', 'FAIL' if bad else 'PASS')
sys.exit(1 if bad else 0)
