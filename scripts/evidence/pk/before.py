#!/usr/bin/env python3
"""The scenarios of tests/test_pack_compact_progress.py against an earlier packer.c (`before.py [COMMIT]`,
default ced200c52, the tree before the fix; db6c01077 is the first fix, before its review; needs git
history). Before the fix, the old pk_compact and the old batch loop are compiled as they were, behind the
new signatures; each scenario runs alone and reports what failed."""
from pathlib import Path
import subprocess, sys, tempfile
root = Path(__file__).resolve().parents[3]
base = sys.argv[1] if len(sys.argv) > 1 else 'ced200c52'
old = subprocess.check_output(['git', '-C', str(root), 'show', f'{base}:src/server/packer.c'], text=True)


def once(s, a, b):
    assert s.count(a) == 1, f'{base}: anchor matches {s.count(a)} times: {a}'
    return s.replace(a, b)


if 'static uint32_t pk_compact_batch(' in old:
    s = old
else:
    a = old.index('        uint32_t built = 0;\n')
    b = old.index('        if (req && built) {', a)
    loop = old[a:b]  # the old batch loop, from pk_group
    batch = ('static uint32_t pk_compact_batch(struct efs_kv *kv, uint8_t group, uint64_t term,\n'
             '    const struct efs_node *nodes, uint32_t count, uint32_t want, uint32_t req)\n{\n' + loop +
             '    return built;\n}\n')
    wrap = ('static uint32_t pk_compact(struct efs_kv *kv, uint8_t group, uint64_t term, const struct efs_node *nodes,\n'
            '    uint32_t count, uint32_t *passed)\n{ *passed = 0; return pk_compact_old(kv, group, term, nodes, count); }\n')
    s = once(old, 'static uint32_t pk_compact(struct efs_kv *kv', '/* One output segment. Returns */\n'
             'static uint32_t pk_compact_old(struct efs_kv *kv')
    batch = batch.replace('pk_compact(kv, group, term, nodes, count)', 'pk_compact_old(kv, group, term, nodes, count)')
    s = once(s, '/* ---- backfill', wrap + batch + '/* ---- backfill')
    s = 'struct pk_stuck { uint64_t id, until; };\n' + s
    at = s.index('\n', s.index('#define PK_COMPACT_MAX')) + 1
    s = s[:at] + '#define PK_STUCK_PERIODS 10u\n' + s[at:]

test = (root / 'tests/test_pack_compact_progress.py').read_text()
test = test[:test.index('\n# Each mutant')]
test = once(test, "s = (root / 'src/server/packer.c').read_text()", 's = SOURCE')
test = once(test, "assert 'uint32_t built = pk_compact_batch(", "assert True or 'uint32_t built = pk_compact_batch(")
ns = {'__file__': str(root / 'tests/test_pack_compact_progress.py'), 'SOURCE': s}
exec(compile(test, 'test_pack_compact_progress.py', 'exec'), ns)
failed = 0
with tempfile.TemporaryDirectory(prefix='efs-pack-before-') as d:
    x = ns['build'](d, ns['compact'], ns['abandon'], 'old')
    for n in range(1, 10):
        r = subprocess.run([x, str(n)], capture_output=True, text=True, timeout=20)
        why = next((l for l in r.stderr.splitlines() if 'ssert' in l), r.stderr.strip()[-200:])
        failed += r.returncode != 0
        print(f'scenario {n} at {base}: ' + ('pass' if not r.returncode else 'FAIL ' + why.replace(d + '/', '')))
print(f'{failed} of 9 scenarios fail at {base}')
