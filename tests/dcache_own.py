"""The own-byte record of struct dcache_ent (K474) for harnesses that compile functions cut out of write.c: paste
block(source) after the struct. It brings the production helpers and a counted-nowhere record allocator; the harness
provides dcache_note_dirty_bytes. Empty for a source without the record (a red-before run)."""
import re

# for a harness that compiles the write-back path without the pool: no reservation to lend
CREDIT = ('struct buf_credit;\n'
          'struct buf_credit *efs_buf_credit_self(void) { return 0; }\n'
          'struct buf_credit *efs_buf_credit_borrow(struct buf_credit *c) { (void)c; return 0; }\n')
PURE = ('dcache_run', 'dcache_own_mark', 'dcache_one_run', 'dcache_overlay_own')
HELD = ('dcache_own_new', 'dcache_own_unused', 'dcache_own_drop', 'dcache_own_give')


# For a test's own set-up and asserts: the record written and read as ranges.
SET = r'''
__attribute__((unused)) static void own_add(struct dcache_ent *e, uint32_t off, uint32_t len) {
    if (!e->own) e->own = efs_buf_record_alloc(DCACHE_OWN_BYTES);
    dcache_own_mark(e->own, off, len, 1);
#ifdef DCACHE_OWN_SINCE /* K501: a written range is in both maps */
    dcache_own_mark(DCACHE_OWN_SINCE(e->own), off, len, 1);
#endif
}
__attribute__((unused)) static void own_zap(struct dcache_ent *e) { if (e->own) efs_buf_record_free(e->own, DCACHE_OWN_BYTES); e->own = NULL; }
__attribute__((unused)) static void own_set(struct dcache_ent *e, uint32_t off, uint32_t len) { own_zap(e); own_add(e, off, len); }
__attribute__((unused)) static uint32_t own_runs(const struct dcache_ent *e) {
    uint32_t a, n, k = 0; for (uint32_t p = 0; dcache_run(e->own, EFS_CHUNK_SIZE, p, &a, &n); p = a + n) k++; return k; }
__attribute__((unused)) static uint32_t own_off0(const struct dcache_ent *e) {
    uint32_t a = 0, n = 0; (void)dcache_run(e->own, EFS_CHUNK_SIZE, 0, &a, &n); return a; }
__attribute__((unused)) static uint32_t own_len0(const struct dcache_ent *e) {
    uint32_t a = 0, n = 0; (void)dcache_run(e->own, EFS_CHUNK_SIZE, 0, &a, &n); return n; }
'''


def _fn(s, name):
    m = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2]


def block(s, held=True, alloc=True):
    if 'dcache_run(' not in s:
        return ''
    out = '\n#include <errno.h>\n' + ''.join(l + '\n' for l in s.split('\n') if l.startswith('#define DCACHE_OWN_'))
    out += ''.join('__attribute__((unused)) ' + _fn(s, n) + '\n' for n in PURE)
    if held:
        if alloc:  # the harness that brings the real bufpool defines OWN_REAL_ALLOC or passes alloc=False
            out += ('#ifndef OWN_REAL_ALLOC\n'
                    'void *efs_buf_record_alloc(uint32_t n) { return calloc(1, n); }\n'
                    'void efs_buf_record_free(void *p, uint32_t n) { (void)n; free(p); }\n'
                    '#endif\n')
        out += 'static void dcache_note_dirty_bytes(int64_t n);\n'
        out += ''.join('__attribute__((unused)) ' + _fn(s, n) + '\n' for n in HELD)
        out += SET
    if 'dcache_covers_published(' in s:  # K490: the old chunk is never covered by the published end here
        out += '#define dcache_covers_published(i, c, o, n) 0\n'
    if 'dcache_stop_refuses(' in s:  # K508: no stop's discard in these harnesses (tests/test_k508_discard_putback.py has it)
        out += '#define dcache_stop_refuses(e) 0\n'
    return out
