#!/usr/bin/env python3
"""k17_replay.py TREE W125 --work EMPTY_DIR --stores DIR --ports P1,P2,P3 NAME...: read files back from kept K017 stores.

TREE holds scripts/evidence/v1 and the built tests/faults/efsd and efs-fuse of the source that wrote the stores; W125 is
its w125_concurrent.py (content model). A new 3-member TCP cluster is started on a COPY of DIR/n1..n3 (DIR is only read),
on the loopback ports the stores were made with, member 1 is mounted afresh and each NAME is read under c1/ before any
compaction is asked for. Each read is saved under WORK/read/NAME and printed as one `REPLAY` line: the versions it equals,
or, for none, its 128 KiB chunk labels (k17_ab_report.py) against the version pair with the fewest OTHER chunks.
Exit 0 every file equals a version; 3 one equals none or stays unreadable; 1 the cluster or mount failed (stores refused
included: nothing in them is edited). --self-check tests the judgement alone.
"""
import shutil, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import k17_ab_report as rep  # noqa: E402


def judge(got, name, model):
    """(equals some version, the text for the REPLAY line)"""
    versions = [model.contents(name, v) for v in range(model.MAX_VERSIONS + 1)]
    same = [v for v, c in enumerate(versions) if c == got]
    if same:
        return True, f'len={len(got)} equals_version={",".join(map(str, same))}'
    tries = [(rep.classify(got, versions[k], versions[k - 1], model.WRITE_CHUNK)[0], k) for k in range(1, len(versions))]
    chunks, k = min(tries, key=lambda t: (t[0]['OTHER'], -t[0]['k'], t[1]))
    return False, (f'len={len(got)} equals_version=none closest k={k} chunks={rep.counts(chunks)} '
                   f'version_lens={",".join(str(len(c)) for c in versions)}')


def self_check():
    import types
    m = types.SimpleNamespace(contents=lambda n, v: (b'', b'ab', b'abc')[v], MAX_VERSIONS=2, WRITE_CHUNK=1 << 20)
    assert judge(b'ab', 'f', m) == (True, 'len=2 equals_version=1')
    ok, said = judge(b'xyz', 'f', m)
    assert not ok and 'equals_version=none' in said and 'chunks=OTHER:1' in said and 'version_lens=0,2,3' in said, said
    print('k17_replay self-check PASS')


def main():
    tree, w125 = Path(sys.argv.pop(1)).resolve(), sys.argv.pop(1)
    sys.path.insert(0, str(tree / 'scripts/evidence/v1'))
    import common as h
    a = h.parse(__doc__, lambda p: [p.add_argument('--stores', type=Path, required=True),
                                    p.add_argument('--ports', required=True), p.add_argument('names', nargs='+')])
    model, v, none = rep.load(w125), h.Verdicts(), []
    c = h.cluster(a, 'k17', [1, 2, 3], h.base_env(a))
    c.ports = {i: int(p) for i, p in zip((1, 2, 3), a.ports.split(','))}

    def body():
        for i in (1, 2, 3):
            shutil.copytree(a.stores / f'n{i}', c.dir / f'n{i}', symlinks=True)
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='6G')
        for i in (1, 2, 3):
            c.wait_log(i, r'listening on ')
        m = h.Mount(c, 1, 'fresh')
        for name in a.names:
            end = time.time() + 60
            while True:
                try:
                    got = (m.path / 'c1' / name).read_bytes()
                    break
                except OSError as e:
                    print(f'read {name}: {e}', flush=True)
                    if time.time() > end:
                        got = None
                        break
                    time.sleep(1)   # a cluster just restarted has no leader yet
            if got is None:
                none.append(name)
                print(f'REPLAY {name} unreadable after 60 s', flush=True)
                continue
            dst = a.work / 'read' / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(got)
            ok, said = judge(got, name, model)
            if not ok:
                none.append(name)
            print(f'REPLAY {name} {said}', flush=True)
        v.row('K17-replay', not none, f'{len(a.names)} files, {len(none)} equal no version or unreadable')
    rc = h.main(body, v, [c])
    return 3 if none else rc


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-check']:
        self_check()
    else:
        sys.exit(main())
