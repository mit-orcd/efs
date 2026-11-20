#!/usr/bin/env python3
"""Compile/run U3's real-transaction design probe; retain exact inputs outside Git.

Usage: python3 scripts/evidence/u3/pin_resolution_probe.py --out /absolute/new/path
Optional --sanitize enables harness ASan/UBSan, not product sanitizer coverage.
Unrelated txn branches link to aborting sentinels; any sentinel use fails.
No daemon, network, mount, timing result, production mutation or mutant kill.
"""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
# Only these unexercised unrelated branches are stubbed. Public definitions
# are copied verbatim as signatures, so a drifted signature fails compilation.
SENTINELS = {
    'efs_dir_spread_note': 'src/meta/dir_spread.c',
    'efs_kv_lsm_scan_work': 'src/kv/kv_lsm.c',
    'efs_meta_apply_alloc_prepare': 'src/meta/meta_apply/init.c',
    'efs_meta_apply_fence_prepare': 'src/meta/meta_apply/lanes.c',
    'efs_meta_apply_lane_bootstrap': 'src/meta/meta_apply/lanes.c',
    'efs_meta_apply_publication_stage': 'src/meta/meta_apply/pub_stage.c',
    'efs_meta_dir_note_entry': 'src/meta/dir_layout.c',
    'efs_meta_pack_inode': 'src/meta/meta_apply/init.c',
    'efs_meta_unpack_inode': 'src/meta/meta_apply/init.c',
    'efs_session_prepare_namespace': 'src/meta/session.c',
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--sanitize', action='store_true')
    ap.add_argument('--variant', choices=['normal', 'wrong-order', 'split', 'owner-bypass', 'unavailable-abort', 'dest-version'], default='normal')
    args = ap.parse_args()
    out = args.out.resolve()
    if out == ROOT or ROOT in out.parents:
        ap.error('--out must be outside the Git work tree')
    out.mkdir(parents=True, exist_ok=False)
    signatures = []
    for name, source in SENTINELS.items():
        text = (ROOT / source).read_text()
        matches = re.findall(r'^(?:int|void) ' + re.escape(name) + r'\([^;]*?\)\s*\n\{', text, re.M)
        assert len(matches) == 1, (name, len(matches))
        signature = matches[0].rstrip().removesuffix('{').rstrip()
        signatures.append(signature + '\n{ fprintf(stderr, "UNEXPECTED SENTINEL: ' + name + '\\n"); abort(); }\n')
    stub = out / 'unexercised-sentinels.c'
    stub.write_text('#include "efs/txn.h"\n#include "efs/meta_apply.h"\n#include "efs/kv_lsm.h"\n#include "efs/dir_spread.h"\n#include "efs/dir_layout.h"\n#include "efs/session.h"\n#include <stdio.h>\n#include <stdlib.h>\n' + '\n'.join(signatures))
    sources = ['scripts/evidence/u3/pin_resolution_probe.c', 'src/meta/txn.c',
               'src/kv/kv_mem.c', 'src/kv/kv_key.c', 'src/sim/opid.c']
    for source in sources:
        dest = out / 'sources' / source
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / source).read_bytes())
    identity = {source: hashlib.sha256((ROOT / source).read_bytes()).hexdigest()
                for source in sources + list(dict.fromkeys(SENTINELS.values()))}
    for header in sorted((ROOT / 'include').rglob('*.h')) + [ROOT / 'src/kv/kv_order.h']:
        rel = header.relative_to(ROOT)
        data = header.read_bytes()
        dest = out / 'sources' / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        identity[str(rel)] = hashlib.sha256(data).hexdigest()
    identity['unexercised-sentinels.c'] = hashlib.sha256(stub.read_bytes()).hexdigest()
    (out / 'SOURCE-SHA256.json').write_text(json.dumps(identity, indent=2) + '\n')
    compiler = os.environ.get('CC', 'cc')
    version = subprocess.run([compiler, '--version'], capture_output=True)
    (out / 'compiler.log').write_bytes(version.stdout + version.stderr)
    flags = ['-std=c99', '-D_GNU_SOURCE', '-O1', '-g', '-Iinclude', '-Isrc/common']
    if args.variant != 'normal':
        flags += ['-DU3_PROBE_' + args.variant.upper().replace('-', '_')]
    if args.sanitize:
        flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
    binary = out / 'pin-resolution-probe'
    command = [compiler] + flags + sources + [str(stub), '-o', str(binary)]
    built = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (out / 'build.log').write_bytes(built.stdout)
    git_head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True)
    result = {'git_head': git_head.stdout.strip(), 'platform': platform.platform(),
              'python': sys.version, 'build_command': command, 'build_rc': built.returncode,
              'kind': 'real txn + mem KV design probe; NOT product/Linux/live/sanitizer qualification'}
    if built.returncode == 0:
        result['binary_sha256'] = hashlib.sha256(binary.read_bytes()).hexdigest()
        run = subprocess.run([str(binary)], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (out / 'run.log').write_bytes(run.stdout)
        result.update(run_command=[str(binary)], run_rc=run.returncode)
    (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return built.returncode or result.get('run_rc', 1)


if __name__ == '__main__':
    sys.exit(main())
