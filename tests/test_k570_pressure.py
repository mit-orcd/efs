#!/usr/bin/env python3
"""K570: count entries in the pressure scan for every production call site."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
w = (root / 'src/client/write.c').read_text()
fuse = root / 'src/client/efs_fuse'
fixture = root / 'tests/test_pressure_index.py'
ns = {'__file__': str(fixture)}
exec(compile(fixture.read_text().split('with tempfile.TemporaryDirectory(')[0], str(fixture), 'exec'), ns)
# Keep the actual index walk and ownership predicate. Count chain entries,
# including rejects, independently of the number of occupied bitmap words.
code = ns['code'].split('static efs_ino_t oracle(')[0]
loop = 'for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {'
walk = code.index('efs_ino_t efs_dcache_pressure_')
scan = code[walk:]
assert scan.count(loop) == 1
code = code[:walk] + 'static unsigned visits;\n' + scan.replace(loop, loop + ' visits++;')
calls = []
for path in ('write.c', 'append.c'):
    calls += re.findall(r'efs_dcache_pressure_(?:ino|scan)\((?:after|0)(?:, 1)?\)', (fuse / path).read_text())
assert len(calls) == 5, calls
assert calls[1:] == ['efs_dcache_pressure_ino(after)', 'efs_dcache_pressure_ino(0)'] * 2
code += r'''
int main(void)
{
    for (int i = 0; i < DCACHE_SHARDS; i++)
        assert(!pthread_mutex_init(&g_dcache.shard[i], NULL));
    for (unsigned i = 0; i < 2000; i++) {
        struct dcache_ent *e = &g_dcache.e[i];
        e->ino = 2001 - i; /* first encountered is deliberately not the minimum */
        e->data = (void *)1;
        e->dirty = 1;
        dcache_index_set(g_dcache.pressure_slots, i);
    }
    efs_ino_t after = 1000;
    unsigned first = 0;
    efs_ino_t result;
'''
for i, label in enumerate(('admission-any', 'foreground-next', 'foreground-wrap',
                           'background-next', 'background-wrap')):
    code += f'''
    visits = 0;
    result = {calls[i]};
    printf("{label} calls=1 entries=%u result=%llu\\n", visits, (unsigned long long)result);
'''
    if i == 0:
        code += '    assert(result); first = visits;\n'
    else:
        code += '    assert(visits == 2000 && result == %d);\n' % (1001 if i % 2 else 2)
code += r'''
    for (int i = 0; i < DCACHE_SHARDS; i++) {
        assert(!pthread_mutex_trylock(&g_dcache.shard[i]));
        pthread_mutex_unlock(&g_dcache.shard[i]);
    }
    assert(!efs_dcache_pressure_ino(UINT64_MAX));
    for (unsigned i = 0; i < 2000; i++)
        g_dcache.e[i].dirty = 0;
    visits = 0;
    assert(!ANY_CALL && visits == 2000);
    assert(!efs_dcache_pressure_ino(0));
    printf("empty calls=1 entries=%u\n", visits);
    return first != 1;
}
'''.replace('ANY_CALL', calls[0])
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp) / 'count.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-pthread', '-Wall',
                   '-Wextra', '-Wno-unused-function', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=10)
print('K570 PASS')
