#!/usr/bin/env python3
"""K190: five broken copies of the reader fix, each of which a unit test must refuse.

reader_mutants.py: run from the repository root. Writes each copy of the raft_host sources to a temporary directory,
runs the test on it, prints the first failing assertion. Exit 1 if a copy passes or fails for another reason.
"""
import re, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import csrc  # noqa: E402

UNIT, LOOP = 'tests/test_getchunks_collect_retry.py', 'tests/test_stage3_getchunks_proofs.py'
GROUP = '            if (lg != ig)\n                continue;\n'
MUTANTS = (  # name, test, text in the source, replacement
    ('branch dropped', UNIT, GROUP, '            if (lg == ig || lg != ig)\n                continue;\n'),
    ('both groups', UNIT, GROUP, '            if (lg != ig && lg == ig)\n                continue;\n'),
    ('no skip without a pin', UNIT, '            if (pin == EFS_OK)\n                continue;\n', ''),
    ('scan per chunk', UNIT, '            if (pin > 0)\n                pin', '            pin'),
    ('no recheck', LOOP, '                             again.active_lanes != row.active_lanes ||\n', ''),
)


def main():
    source = csrc.module('raft_host')
    bad = 0
    with tempfile.TemporaryDirectory(prefix='efs-k190m-') as d:
        for name, test, text, new in MUTANTS:
            assert source.count(text) == 1, f'{name}: anchor not found exactly once'
            path = Path(d) / 'raft_host.c'
            path.write_text(source.replace(text, new))
            r = subprocess.run([sys.executable, test, str(path)], capture_output=True, text=True, timeout=120)
            hit = re.search(r'Assertion.*', r.stdout + r.stderr)
            killed = r.returncode != 0 and hit
            bad += not killed
            print(f'{name}: {"killed: " + hit[0] if killed else f"NOT KILLED, rc {r.returncode}"}')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
