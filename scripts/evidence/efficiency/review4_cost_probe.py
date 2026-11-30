#!/usr/bin/env python3
"""Read-only review diagnostics; source-extracted counts, not a latency gate."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess

from review3_cost_probe import run

ROOT = Path(__file__).resolve().parents[3]


def between(text, first, after):
    start = text.index(first)
    return text[start:text.index(after, start)]


def dirty_probe():
    # Reuse the actual fixed collection/closure and its admission controls.
    from e7_dirty_probe import fixture
    return fixture()


def codec_probe():
    # The local codecs are gone. Exercise actual operation call sites instead.
    import sys
    sys.path.insert(0, str(ROOT / 'tests'))
    try:
        import test_sim_be64_d5
        code = test_sim_be64_d5.source()
    finally:
        sys.path.pop(0)
    tail = '    return 0;\n}\n'
    assert code.endswith(tail)
    payload = json.dumps({'operation_value_offset_cases': 40, 'stubbed_dependencies': True})
    return '#include <stdio.h>\n' + code[:-len(tail)] + '    puts(' + json.dumps(payload) + ');\n' + tail


def docs_probe():
    path = ROOT / 'docs/status/README.md'
    text = path.read_text()
    ancestor = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', 'acc5047f0', 'HEAD'])
    assert ancestor.returncode in (0, 1)
    return {'status_index_lines': len(text.splitlines()), 'status_index_words': len(text.split()),
            'k174_landing_entry': next(line for line in text.splitlines() if line.startswith('| K174 ')),
            'r3_fix_is_ancestor': ancestor.returncode == 0,
            'k174_state': next(line for line in (ROOT / 'docs/status/k/K174.md').read_text().splitlines() if line.startswith('- State:'))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    inputs = ['src/meta/query_disk.c', 'src/meta/query_disk_incremental.h', 'include/efs/query_catalog.h',
              'include/efs/metadata.h', 'include/efs/byteorder.h', 'docs/status/README.md', 'docs/status/k/K174.md',
              *[f'src/sim/sim_{tag}.c' for tag in ('lock', 'sess', 'txn', 'ns')],
              'scripts/evidence/efficiency/review3_cost_probe.py', 'scripts/evidence/efficiency/review4_cost_probe.py',
              'scripts/evidence/efficiency/e7_dirty_probe.py', 'tests/test_sim_be64.py', 'tests/test_sim_be64_d5.py']
    report = {'source': subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
              'platform': platform.platform(), 'python': platform.python_version(),
              'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in inputs},
              'limitation': 'Synthetic source-extracted helper counts and byte equivalence; no live performance or full product qualification.'}
    for name, factory in [('dirty-directories', dirty_probe), ('sim-codecs', codec_probe)]:
        report[name] = run(name, factory(), output)
        (output / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    report['documentation'] = docs_probe()
    (output / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
