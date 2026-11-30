#!/usr/bin/env python3
"""The pack-progress model rejects repeated held-source validation deterministically."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
harness = root / 'tests/test_pack_compact_progress.py'
source = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 else harness.read_text()
# Evaluate only the model definition, without compiling/running the full test.
ns = {'__file__': str(harness)}
exec(compile(source[:source.index('\ncompact =')], str(harness), 'exec'), ns)
head = ns['head']
start = head.index('int efs_lease_any(')
brace = head.index('{', start)
depth = 1
end = brace + 1
while depth:
    depth += (head[end] == '{') - (head[end] == '}')
    end += 1
oracle = head[start:end]
prefix = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
struct efs_kv;
typedef uint64_t efs_ino_t;
#define NFILE 8192
static struct { int held; } file[NFILE];
static uint64_t held_checked[NFILE] __attribute__((unused));
static uint64_t clock_ns __attribute__((unused)) = 1000000000000ull;
'''
main = r'''
int main(int argc, char **argv)
{
    (void)argv;
    file[0].held = 1;
    assert(efs_lease_any(0, 100, 1) == 1);
    if (argc > 1) return efs_lease_any(0, 100, 1) != 1;
    ++clock_ns;
    assert(efs_lease_any(0, 100, 1) == 1);
    file[0].held = 0;
    assert(!efs_lease_any(0, 100, 1));
    assert(!efs_lease_any(0, 100, 1));
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pack-refusal-') as tmp:
    c, exe = Path(tmp) / 'oracle.c', Path(tmp) / 'oracle'
    c.write_text(prefix + oracle + main)
    subprocess.check_call([os.environ.get('CC', 'cc'), '-O2', '-std=gnu11', '-Wall', '-Werror',
                           str(c), '-o', str(exe)])
    subprocess.check_call([str(exe)])
    rejected = subprocess.run([str(exe), 'repeat'], capture_output=True)
    assert rejected.returncode != 0, 'model accepted a repeated held-source validation'
    assert b'held source revalidated without time advancing' in rejected.stderr, rejected.stderr
print('pack progress refusal oracle: repeated held source fails; advancing time and unheld source PASS')
