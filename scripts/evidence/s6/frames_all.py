# frames_all.py ROOT: tests/test_txn_stack_frames.py's own functions and limits, every source and both mutants, no early stop
import sys
from pathlib import Path
p = Path(sys.argv[1]) / 'tests/test_txn_stack_frames.py'
head = p.read_text().split("with tempfile.TemporaryDirectory(prefix='efs-txn-frames-')")[0]
g = {'__file__': str(p), '__name__': 'frames'}
exec(compile(head, str(p), 'exec'), g)
print('compiler:', g['ver'].splitlines()[0]); print('cc:', ' '.join(g['cc'])); print('flags:', ' '.join(g['flags']))
with g['tempfile'].TemporaryDirectory(prefix='efs-frames-all-') as d:
    for i, rel in enumerate(g['DEFAULT']):
        fr = g['frames'](rel, (g['root'] / rel).read_text(), f'{d}/g{i}')
        o = g['over'](rel, fr)
        print('source', rel, 'functions', len(fr), 'over', len(o))
        for f, n in sorted(o.items(), key=lambda x: -x[1]):
            row = g['FRAMES'].get(rel, {}).get(f)
            print('  OVER', f, n, 'limit', row[1] if row else g['DEFAULT'][rel], 'measured-gcc11', row[0] if row else '-')
    for i, (rel, text) in enumerate(g['mutants']()):
        o = g['over'](rel, g['frames'](rel, text, f'{d}/m{i}'))
        base = {'host_report_once', 'server_raft_host_mkdir', 'server_raft_host_rename_at', 'host_put_orphan_pass'}
        print('mutant', rel, 'refused' if o else 'NOT refused', 'over-besides-the-four:', {f: n for f, n in o.items() if rel.endswith('txn.c') or f not in base})
