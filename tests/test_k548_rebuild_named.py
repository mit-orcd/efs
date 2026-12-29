#!/usr/bin/env python3
"""K548: every efsd option that a log line tells an operator to run is one this efsd knows.

Takes each "efsd --x" from the string literals under src/ and runs ./efsd --x with no storage path, which starts
nothing. FAIL while a line names an option the binary answers "Unknown argument" to (the server join without K548).
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
named = {}
for p in sorted((ROOT / 'src').rglob('*.c')):
    text = re.sub(r'"[ \t]*\n[ \t]*"', '', p.read_text(errors='replace'))   # join adjacent literals
    for lit in re.findall(r'"(?:[^"\\\n]|\\.)*"', text):
        for opt in re.findall(r'\befsd (--[a-z][a-z-]*)', lit):
            named.setdefault(opt, p.relative_to(ROOT))
assert '--rebuild-kv' in named, f'no line names the rebuild: {named}'
bad = []
for opt, where in sorted(named.items()):
    r = subprocess.run([str(ROOT / 'efsd'), opt], capture_output=True, text=True, timeout=30)
    if 'Unknown argument' in r.stdout + r.stderr:
        bad.append(f'{opt} (named in {where})')
print(f'FAIL efsd does not know: {bad}' if bad else f'PASS {sorted(named)}', 'test_k548_rebuild_named')
raise SystemExit(1 if bad else 0)
