#!/usr/bin/env python3
"""Reproduce the two qualification sidecars for frozen source 65615f71e.

The candidate tree is never edited. Limits, scanner and test budgets remain
those of its pinned controller; output is a separate qualification driver.
"""
import argparse
import hashlib
import json
from pathlib import Path

BASE_SHA256 = '053bec53567467913bcaf275c3ccf085548440123c36f8209559dfcdeaafd9ad'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['timing', 'two-jobs'])
    p.add_argument('--controller', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    raw = a.controller.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE_SHA256:
        p.error('controller is not the pinned 65615f71e qualification source')
    text = raw.decode()
    if a.mode == 'two-jobs':
        old, new = "EFS_TEST_JOBS='4'", "EFS_TEST_JOBS='2'"
    else:
        old = """  for name in ['k38_shared_chunk_pressure','stop_progress']:
   budget=budgets['python3 tests/test_'+name+'.py']
   for i in range(3):run(name+'-'+str(i+1),[sys.executable,'tests/test_'+name+'.py'],budget)"""
        new = """  for name,cmd,key in [('crc32',['./tests/test_crc32'],'./tests/test_crc32'),('k131_rename_open',[sys.executable,'tests/test_k131_rename_open.py'],'python3 tests/test_k131_rename_open.py')]:
   for i in range(3):run(name+'-'+str(i+1),cmd,budgets[key])"""
    if text.count(old) != 1:
        p.error('expected exactly one controller substitution')
    output = text.replace(old, new).encode()
    with a.out.open('xb') as f:
        f.write(output)
    print(json.dumps({'mode': a.mode, 'base_sha256': BASE_SHA256,
                      'output': str(a.out),
                      'sha256': hashlib.sha256(output).hexdigest()}))


if __name__ == '__main__':
    main()
