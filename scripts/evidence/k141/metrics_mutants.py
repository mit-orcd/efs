#!/usr/bin/env python3
"""K141 compiler control and reporter failure semantics, without editing source."""
import argparse
import hashlib
import os
from pathlib import Path
import resource
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=False)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
source = (ROOT / 'src/common/metrics.c').read_text()
check = 'if (written!=n || ftruncate(output_fd,n)<0) goto report_done;'
assert source.count(check) == 1
variants = {
    'fixed': source,
    'baseline': source.replace(check, 'if (written==n) (void)ftruncate(output_fd,n);')
                      .replace('report_done:\n', ''),
    'stop-on-error': source.replace(check, 'if (written!=n || ftruncate(output_fd,n)<0) return NULL;')
                           .replace('report_done:\n', ''),
}
results = []
with tempfile.TemporaryDirectory(prefix='k141-metrics-') as directory:
    tree = Path(directory)
    for name in ('tests/test_metrics.c', 'include/efs/metrics.h'):
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    target = tree / 'src/common/metrics.c'
    target.parent.mkdir(parents=True)
    for name, text in variants.items():
        target.write_text(text)
        (args.output / (name + '.source.sha256')).write_text(
            hashlib.sha256(text.encode()).hexdigest() + '\n')
        command = [os.environ.get('CC', 'cc'), '-std=c99', '-D_GNU_SOURCE',
                   '-D_FORTIFY_SOURCE=2', '-O2', '-Wall', '-Wextra', '-Werror',
                   '-pthread', '-Iinclude', 'tests/test_metrics.c', '-o', name]
        with (args.output / (name + '.log')).open('w') as log:
            build = subprocess.run(command, cwd=tree, stdout=log, stderr=subprocess.STDOUT)
            run = None
            if build.returncode == 0:
                run = subprocess.run([str(tree / name), 'sink-errors'], cwd=tree,
                                     stdout=log, stderr=subprocess.STDOUT, timeout=5)
        rc = None if run is None else run.returncode
        results.append((name, build.returncode, rc))
        print(name, 'build', build.returncode, 'run', rc, flush=True)
        (args.output / (name + '.rc')).write_text(f'build={build.returncode} run={rc}\n')
assert results == [('fixed', 0, 0), ('baseline', 1, None), ('stop-on-error', 0, -6)], results
print('PASS: baseline compiler control and stop-on-error behavioral mutant killed')
