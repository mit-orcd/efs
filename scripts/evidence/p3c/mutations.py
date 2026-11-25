#!/usr/bin/env python3
"""Bounded local settlement controls; never treats compile errors as kills.

Run from any directory; --out must be a fresh directory outside tracked source
(or under ignored artifacts). Sources/logs are retained; no cleanup or remote I/O.
The five common controls work against devel; dedup control needs the candidate.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--out', type=Path, required=True)
p.add_argument('--owner', type=Path, default=root/'src/client/put_ticket_owner.c')
a = p.parse_args()
a.out.mkdir(parents=True, exist_ok=False)
source = a.owner.read_text()
start = source.index('static void settle_forget(')
end = source.index('\n}', start) + 2
body = source[start:end]
controls = [
 ('ignore-ack', 'if (leading ? j >= mask : !(mask >> j & 1u)) continue;', 'if (0 && (leading ? j >= mask : !(mask >> j & 1u))) continue;'),
 ('wrong-sequence', 'ledger_find(t[j].id.seq)', 'ledger_find(t[j].id.seq + 2)'),
 ('no-notification', 'efs_client_stripe_closed(&t[j]);', '(void)t[j];'),
 ('wrong-notification', 'efs_client_stripe_closed(&t[j]);', 'efs_client_stripe_closed(&t[0]);'),
 ('skip-last-ack', 'j < n;', 'j + 1 < n;'),
]
if 'if (k < count && at[k] == index) continue;' in body:
 controls.append(('duplicate-retirement', 'if (k < count && at[k] == index) continue;', '/* deliberately fail to deduplicate */'))
rows = []
for name, old, new in [('control', '', '')] + controls:
 if old and body.count(old) != 1:
  raise SystemExit('mutation anchor must occur exactly once: ' + name)
 changed = source if not old else source[:start] + body.replace(old,new) + source[end:]
 path = (a.out/(name+'.c')).resolve(); path.write_text(changed)
 env = dict(os.environ, EFS_PUT_OWNER_SOURCE=str(path))
 try:
  run = subprocess.run([sys.executable,str(root/'tests/test_put_ticket_compact.py')],
      env=env, capture_output=True, text=True, timeout=150)
  log = run.stdout + run.stderr
  compiled = 'P3C_COMPILED' in run.stdout
  # A compiler error, timeout, signal alone, or sanitizer setup error is not a kill.
  assertion = 'Assertion failed:' in log or 'Assertion `' in log
  verdict = ('PASS' if run.returncode == 0 else 'FAIL') if name == 'control' else (
      'KILLED' if compiled and assertion and run.returncode != 0 else
      'SURVIVED' if run.returncode == 0 else 'ERROR')
  rc = run.returncode
 except subprocess.TimeoutExpired as e:
  log = str(e); verdict = 'ERROR'; rc = None
 (a.out/(name+'.log')).write_text(log)
 rows.append(dict(name=name, verdict=verdict, exit=rc,
                  sha256=hashlib.sha256(changed.encode()).hexdigest()))
 print(name,verdict,flush=True)
(a.out/'results.json').write_text(json.dumps(rows,indent=2)+'\n')
raise SystemExit(0 if all(r['verdict'] == ('PASS' if r['name']=='control' else 'KILLED') for r in rows) else 1)
