#!/usr/bin/env python3
"""Reproduce three memory-batch mutant kills without altering the checkout."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
BASE = 'a102e2b78d53c541a70592ff0db9a5963e7c4a6a'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', required=True, type=Path)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=False)
source = (ROOT / 'src/kv/kv_mem.c').read_text()
regression = (ROOT / 'tests/test_kv_mem_batch_work.py').read_text()
old = subprocess.check_output(['git', 'show', BASE + ':src/kv/kv_mem.c'], cwd=ROOT, text=True)
variants = {
    'whole_store_clone': old,
    'reverse_commit_order': source.replace(
        '    for (i = 0; i < n; i++) {\n        struct kv_rec *r = prepared[i].rec;',
        '    for (i = n; i-- > 0;) {\n        struct kv_rec *r = prepared[i].rec;'),
    'rollback_leak': source.replace('        free_list(prepared[i].rec);',
                                    '        (void)prepared[i].rec;'),
}
results = []
for name, mutated in variants.items():
    assert mutated != source, name + ': mutation did not change the source'
    with tempfile.TemporaryDirectory(prefix='efs-mem-mutant-') as tmp:
        path = Path(tmp) / 'kv_mem.c'
        path.write_text(mutated.replace('#include "kv_order.h"',
                                        '#include ' + json.dumps(str(ROOT / 'src/kv/kv_order.h'))))
        runner = Path(tmp) / 'test.py'
        runner.write_text(regression.replace(
            'ROOT = Path(__file__).resolve().parents[1]', 'ROOT = Path(' + repr(str(ROOT)) + ')'
        ).replace("str(ROOT / 'src/kv/kv_mem.c')", repr(str(path))))
        result = subprocess.run([sys.executable, str(runner)], capture_output=True, text=True,
                                env=dict(os.environ, PYTHONPATH=str(ROOT / 'tests')))
        output = result.stdout + result.stderr
        (args.output / ('mutant-' + name + '.log')).write_text(output)
        # A compile/import failure is not a mutant kill. This line precedes
        # the runtime work/order/rollback assertions in the real regression.
        ran = 'batch staging allocations=' in output
        results.append(dict(mutant=name, rc=result.returncode, runtime_reached=ran,
                            killed=ran and result.returncode != 0))
(args.output / 'mutants.json').write_text(json.dumps(results, indent=2) + '\n')
print(json.dumps(results))
assert all(row['killed'] for row in results)
