#!/usr/bin/env python3
"""Qualification compiler wrapper: compile and verify instrumentation before temp removal."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import time

mode = os.environ['EFS_CC_MODE']
assert mode in ('asan', 'tsan')
flags = ['-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-g'] if mode == 'asan' else ['-fsanitize=thread', '-g']
compiler = shlex.split(os.environ.get('EFS_REAL_CC', 'gcc'))
args = sys.argv[1:]
record = {'source_commit': os.environ['EFS_QUAL_SOURCE'], 'test': os.environ['EFS_QUAL_TEST'],
          'mode': mode, 'argv': compiler + flags + args, 'pid': os.getpid(), 'time_ns': time.time_ns()}
r = subprocess.run(record['argv'])
record['compiler_rc'] = r.returncode
output = None
for i, arg in enumerate(args):
    if arg == '-o' and i + 1 < len(args):
        output = Path(args[i + 1])
    elif arg.startswith('-o') and len(arg) > 2:
        output = Path(arg[2:])
status = r.returncode
if status == 0 and output and output.is_file():
    data = output.read_bytes()
    nm = subprocess.run(['nm', str(output)], capture_output=True, text=True)
    executable = bool(output.stat().st_mode & stat.S_IXUSR)
    marker = '__asan_init' if mode == 'asan' else '__tsan_init'
    marker_ok = nm.returncode == 0 and marker in nm.stdout
    ldd = subprocess.run(['ldd', str(output)], capture_output=True, text=True) if executable else None
    links_ok = not executable or (ldd.returncode == 0 and
        (('libasan' in ldd.stdout and 'libubsan' in ldd.stdout) if mode == 'asan' else 'libtsan' in ldd.stdout))
    prefix = Path(os.environ['EFS_CC_PROOF_DIR']) / str(record['time_ns'])
    prefix.parent.mkdir(parents=True, exist_ok=True)
    prefix.with_suffix('.nm').write_text(nm.stdout + nm.stderr)
    if ldd:
        prefix.with_suffix('.ldd').write_text(ldd.stdout + ldd.stderr)
    record.update(output=str(output), output_sha256=hashlib.sha256(data).hexdigest(),
                  executable=executable, marker=marker, marker_ok=marker_ok,
                  links_ok=links_ok, verified=bool(marker_ok and links_ok), proof_prefix=str(prefix))
    if not record['verified']:
        print('FAIL: compiler returned success without required sanitizer marker/runtime linkage', file=sys.stderr)
        status = 97
elif status == 0:
    record.update(verified=False, reason='successful invocation produced no named output')
    status = 98
line = (json.dumps(record, sort_keys=True) + '\n').encode()
fd = os.open(os.environ['EFS_CC_PROOF_LOG'], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
try:
    assert os.write(fd, line) == len(line)
finally:
    os.close(fd)
sys.exit(status)
