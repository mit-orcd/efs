#!/usr/bin/env python3
"""K508 unit: each put-back of a failed upload, RUN after the unmount's discard set its mark: none marks the chunk unsaved.

Drives the real dcache_flush_slot_inner_budgeted() (on tests/test_slot_flush_node_move.py's harness) through its five
put-backs and dcache_steal_dirty_budgeted() (on tests/test_k274_lazy_load.py's) through its two; each also with no mark,
where the chunk must be put back. The steal's third exit is a fault hook (EFS_FAULTS) and dcache_flush_keep() is in
tests/test_k508_discard_putback.py. usage: test_k508_putback_sites.py [WRITE_C]"""
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
import sanitize_env

argv, sys.argv = sys.argv, sys.argv[:1]
src = Path(argv[1]).read_text() if len(argv) > 1 else (root / 'src/client/write.c').read_text()


def harness(name, stop_at):
    ns = {'__file__': str(root / 'tests' / name)}
    exec((root / 'tests' / name).read_text().split(stop_at)[0], ns)
    return ns


def stop_code(fn):
    """The product's mark and give-up; a tree without them has a mark nothing reads."""
    if 'dcache_stop_refuses(' not in src:
        return 'static const char *g_stop_discarded;\n'
    return 'static const char *g_stop_discarded;\n' + fn('dcache_give_up_at_stop') + '\n' + fn('dcache_stop_refuses') + '\n'


def sub(text, old, new, n=1):
    assert text.count(old) == n, (old, text.count(old))
    return text.replace(old, new)


def build(text, extra, d, name):
    c, exe = Path(d) / (name + '.c'), Path(d) / name
    c.write_text(text)
    subprocess.run([*shlex.split('cc'), *sanitize_env.cflags(), '-std=gnu11', '-D_GNU_SOURCE', '-Wall',
                    '-Wno-unused-function', '-Wno-unused-variable', '-pthread', '-g', *extra, str(c), '-o', str(exe)], check=True)
    return exe


# ---- the slot flush
ns = harness('test_slot_flush_node_move.py', '\nALL = (')
ns['WRITE'] = ns['write'] = src
slot = ns['source_text']()
slot = slot.replace('#define dcache_stop_refuses(e) 0\n', '')
mark = 'if (stop_now) g_stop_discarded = "unmount-enospc";'
slot = sub(slot, 'void *efs_buf_alloc(uint32_t n) { return malloc(n); }',
           'static int stop_now, allocs, fail_alloc;\nstatic void set_mark(void);\n'
           'void *efs_buf_alloc(uint32_t n) { if (++allocs == fail_alloc) { set_mark(); return NULL; } return malloc(n); }')
slot = sub(slot, '    (void)ino; (void)ci;\n    if (!merged)', '    (void)ino; (void)ci;\n    if (fetch_fails) { set_mark(); return EFS_ERR_IO; }\n    if (!merged)')
slot = sub(slot, 'static int merged; /*', 'static int fetch_fails;\nstatic int merged; /*')
slot = sub(slot, '(void)ci; (void)body; (void)len; (void)bg; (void)seq;', 'set_mark(); (void)ci; (void)body; (void)len; (void)bg; (void)seq;')
slot = sub(slot, 'static struct dcache_ent *reused_node;', 'static struct dcache_ent *reused_node;\nstatic void set_mark(void);')
body = ns['function']('dcache_flush_slot_inner_budgeted')
slot = sub(slot, body, stop_code(ns['function']) + 'static void set_mark(void) { ' + mark + ' }\n' + body)
slot = slot[:slot.index('int main(int argc, char **argv)')] + r'''
int main(int argc, char **argv)
{
    (void)argc;
    const char *site = argv[1];
    stop_now = argv[2][0] == '1';
    int whole = !strncmp(site, "whole", 5);
    struct dcache_ent *n = &g_dcache.e[0];
    *n = (struct dcache_ent){.ino = 1, .ci = 0, .len = CS, .have_base = 1, .dirty = 1, .on_dirty = 1,
                             .base_gen = whole ? EFS_CHUNK_BASE_UNCOND : 7, .wend = CS, .pin_held = 1};
    n->data = malloc(CS);
    memset(n->data, 'W', CS);
    dirty_bytes = CS;
    if (!whole) { merged = 1; own_set(n, 0, 10); }
    fail_alloc = !strcmp(site, "base_alloc") ? 2 : 0;
    fetch_fails = !strcmp(site, "base_fetch");
    /* the PUT runs the harness's "moved_bodyless" drop for the whole image with no body left */
    kase = !strcmp(site, "whole_nobody") ? "moved_bodyless" : "control";
    int rc = dcache_flush_slot_inner_budgeted(0, 0, 0);
    struct dcache_ent *e = dcache_find_meta(0, 1, 0);
    assert(rc != EFS_OK && e);
    if (stop_now)
        return e->dirty || e->on_dirty || dirty_bytes != 0;
    return !(e->dirty && e->data);
}
'''
# ---- the steal
k = harness('test_k274_lazy_load.py', 'MUTANTS = [')
steal = k['program'](src)
steal = steal.replace('#define dcache_stop_refuses(e) 0 /* K508: no stop here */\n', '')
steal = sub(steal, 'void *efs_buf_alloc_result(uint32_t n, int *rc) { *rc = EFS_OK; return malloc(n); }',
            'static int stop_now, allocs, fail_alloc, fetch_fails;\nstatic void set_mark(void);\n'
            'void *efs_buf_alloc_result(uint32_t n, int *rc) { *rc = EFS_OK; if (++allocs == fail_alloc) '
            '{ set_mark(); *rc = EFS_ERR_NOMEM; return NULL; } return malloc(n); }')
steal = sub(steal, '    (void)i; (void)c; reads++; memset(b, \'B\', n);',
            '    (void)i; (void)c; reads++; if (fetch_fails) { set_mark(); return EFS_ERR_IO; } memset(b, \'B\', n);')
body = k['fn'](src, 'dcache_steal_dirty_budgeted')
steal = sub(steal, body, stop_code(lambda name: k['fn'](src, name)) + 'static void set_mark(void) { ' + mark + ' }\n' + body)
steal = steal[:steal.index('int main(void) {')] + r'''
int main(int argc, char **argv)
{
    (void)argc;
    stop_now = argv[2][0] == '1';
    reset();
    static uint8_t half[CS / 2];
    memset(half, 'W', sizeof(half));
    assert(dcache_load_and_patch(7, 0, 0, half, CS / 2, CS) == 0); /* a gap: the flush reads the base */
    struct dcache_ent *e = &g_dcache.e[0];
    allocs = 0;
    fail_alloc = !strcmp(argv[1], "base_alloc") ? 2 : 0;
    fetch_fails = !strcmp(argv[1], "base_fetch");
    uint8_t *copy; uint32_t len, end, off, n; uint64_t bg, seq; struct efs_chunk_entry obs; int have = 0;
    assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) < 0);
    if (stop_now)
        return e->dirty || e->data != NULL;
    return !(e->dirty && e->data);
}
'''
bad = 0
with tempfile.TemporaryDirectory(prefix='efs-k508s-') as d:
    slot_exe = build(slot, ['-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                            str(root / 'src/client/put_window.c'), str(root / 'src/client/progress.c')], d, 'slot')
    steal_exe = build(steal, ['-I' + str(root / 'include'), str(root / 'src/common/common.c')], d, 'steal')
    for exe, fun, sites in ((slot_exe, 'slot flush', ('base_alloc', 'base_fetch', 'whole_body', 'whole_nobody', 'partial_put')),
                            (steal_exe, 'steal', ('base_alloc', 'base_fetch'))):
        for site in sites:
            for stop, want in (('0', 'no mark: put back'), ('1', 'after the discard: not put back')):
                r = subprocess.run([str(exe), site, stop], capture_output=True, text=True, timeout=30)
                named = stop == '0' or 'force-discard ino=' in r.stderr
                ok = r.returncode == 0 and named
                bad += not ok
                print(f"{'ok  ' if ok else 'FAIL'} {fun} {site}, {want}" + ('' if ok else f' (rc={r.returncode} named={named}) {r.stderr[-200:]}'))
print('K508 put-back sites: %s' % ('FAIL' if bad else 'PASS'))
sys.exit(bad != 0)
