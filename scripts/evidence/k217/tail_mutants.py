"""Mutants of dcache_cut_at_lost and its three calls; each must fail a unit harness. Usage, from the repository
root: python3 scripts/evidence/k217/tail_mutants.py <empty scratch dir>"""
import os, subprocess, sys
from pathlib import Path
S = Path(sys.argv[1])
src = Path('src/client/write.c').read_text()
calls = {
    'steal': '    if (!dcache_cut_at_lost(e, s)) {\n        pthread_mutex_unlock(mu);\n        pthread_mutex_unlock(io);\n        return 0;\n    }\n',
    'inline': '        if (!dcache_cut_at_lost(e, s)) {\n            e = e->next;\n            continue;\n        }\n',
    'replay': '    if (!dcache_cut_at_lost(e, s)) {\n        pthread_mutex_unlock(dcache_mu(s));\n        pthread_mutex_unlock(io);\n        return EFS_OK;\n    }\n',
}
muts = {name: [(old, '')] for name, old in calls.items()}
muts.update({
    'patched-image': [('int whole = e->base_gen == EFS_CHUNK_BASE_UNCOND || !e->nrange,', 'int whole = !e->nrange,')],
    'no-zero-whole': [('        memset(e->data + cut, 0, e->len - cut);\n', '        (void)0;\n')],
    'zero-always': [('    if (whole)\n        memset(e->data + cut', '    if (1)\n        memset(e->data + cut')],
    'no-zero-range': [('            memset(e->data + from, 0, end - from);\n', '')],
    'no-clip': [('            e->rlen[i] -= end - from;\n', '')],
    'keep-end': [('    e->wend = cut;\n', '')],
    'boundary': [('if (lost <= base || lost - base >= e->wend ||', 'if (lost < base || lost - base >= e->wend ||')],
    'no-clean': [('        e->dirty = 0;\n        dcache_dirty_unlink(e, s);\n        dcache_note_dirty_bytes(-(int64_t)e->len);\n    }\n    dcache_pin_release(e);', '        (void)s;\n    }\n    dcache_pin_release(e);')],
    'no-pin': [('    dcache_pin_release(e);\n    return 0;\n}', '    return 0;\n}')],
    'no-abandon': [('    e->committed_object = e->object_gen;\n    e->committed_seq = e->object_seq;\n    if (e->dirty) {', '    if (e->dirty) {')],
})
for name, edits in muts.items():
    t = src
    for old, new in edits:
        assert t.count(old) == 1, (name, old)
        t = t.replace(old, new)
    p = S / ('mutant-' + name + '.c')
    p.write_text(t)
    killed = []
    for s in ('ok', 'fail'):
        r = subprocess.run([sys.executable, 'tests/test_put_window_callers.py', s], env=dict(os.environ, WRITER_TEST_SOURCE=str(p)), capture_output=True, text=True)
        if r.returncode:
            killed.append('put_window ' + s)
    r = subprocess.run([sys.executable, 'tests/test_k38_stale_span_replay.py'], env=dict(os.environ, K38_WRITE_SOURCE=str(p)), capture_output=True, text=True)
    if r.returncode:
        killed.append('k38')
    print(name, 'KILLED by ' + ', '.join(killed) if killed else 'SURVIVED', flush=True)
    p.unlink()
