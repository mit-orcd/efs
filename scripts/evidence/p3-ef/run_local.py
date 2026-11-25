#!/usr/bin/env python3
"""Bounded GETCHUNKS safety/negative controls; no performance or live gate claim."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--out', required=True, type=Path, help='new raw evidence directory')
p.add_argument('--source', type=Path, default=ROOT / 'src/server/raft_host.c')
p.add_argument('--expect-pair', action='store_true')
a = p.parse_args()
a.out.mkdir(parents=True, exist_ok=False)
source = a.source.read_text()
start = source.index('void server_raft_host_getchunks(')
end = source.index('\n}', start) + 2
body = source[start:end]
results = []


def run(name, text, negative=False, pair=False):
    path = a.out / (name + '.c')
    path.write_text(source[:start] + text + source[end:])
    cmd = [sys.executable, str(ROOT / 'tests/test_stage3_getchunks_proofs.py'), str(path)]
    if pair:
        cmd.append('--expect-pair')
    begin = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=45)
        output = r.stdout.decode(errors='replace')
        # A compile failure or timeout does NOT kill a mutant.
        ok = r.returncode == 0
        if negative:
            ok = r.returncode != 0 and 'COMPILE PASS' in output and 'Assertion' in output
        result = dict(name=name, verdict='PASS' if ok else 'FAIL',
                      expected='assertion failure' if negative else 'success',
                      exit=r.returncode, seconds=time.monotonic()-begin, command=cmd)
    except subprocess.TimeoutExpired as e:
        output = (e.stdout or b'').decode(errors='replace')
        result = dict(name=name, verdict='FAIL', reason='harness timeout', command=cmd)
    (a.out / (name + '.log')).write_text(output)
    results.append(result)
    print(name, result['verdict'], flush=True)


run('safety', body, pair=a.expect_pair)
mutants = {
    'no-pending-recheck': ('if (rc == EFS_OK && (pend.n || pend.overflow))', 'if (0)'),
    'ignore-pending-overflow': ('(pend.n || pend.overflow)', '(pend.n)'),
    'ignore-count-change': ('n1 != n2 || ', ''),
    'ignore-stamp-change': ('memcmp(stamp1, stamp2, n1 * sizeof(*stamp1))', '0'),
    'ignore-epoch-change': ('again.content_epoch != row.content_epoch', '0'),
    'ignore-generation-change': ('again.generation != row.generation', '0'),
    'ignore-history-change': ('memcmp(&hist, &hist_again, sizeof(hist))', '0'),
    'shorten-retry-limit': ('attempt == 4', 'attempt == 3'),
    'skip-second-collect': ('rc == EFS_OK && n1 >= 2', '0'),
}
for name, (old, new) in mutants.items():
    if body.count(old) != 1:
        results.append(dict(name=name, verdict='FAIL', reason='mutation anchor is not unique'))
        continue
    run(name, body.replace(old, new), negative=True)
if a.expect_pair:
    old = 'rc = host_read_index_pair(h, first, second, &hint);'
    if body.count(old) == 1:
        run('omit-second-proof', body.replace(old, 'rc = host_read_index(h, first, &hint);'), negative=True)
        run('ignore-pair-failure', body.replace(old, '{ (void)host_read_index_pair(h, first, second, &hint); rc = EFS_OK; }'), negative=True)
    else:
        results.append(dict(name='pair-controls', verdict='FAIL', reason='pair anchor is not unique'))
identity = dict(base=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                source=str(a.source.resolve()), source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                cc=os.environ.get('CC', 'cc'), python=sys.version,
                stage3='NOTRUN', results=results)
(a.out / 'results.json').write_text(json.dumps(identity, indent=2) + '\n')
sys.exit(any(r['verdict'] != 'PASS' for r in results))
