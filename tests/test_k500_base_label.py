#!/usr/bin/env python3
"""K500: the number a cache entry holds as its base is not the generation of its body.

A second flush of a chunk fetches the newer row and sets base_gen to it before its PUT
(dcache_steal_dirty_budgeted), while the body still holds the old bytes. Two readers trust that number:

 report  the record of the first flush's object, not yet reported, is built in that window (dcache_base_gen_of(),
         dcache_object_of()): it must name the row that object was merged on, or the members take it over another
         mount's write. No upload window or held unit delays a REPORT (report_fill_owned, report_units_shape).
 read    dcache_image_current() must not take the old body for the newer row.

Stubs, as in production: the PUT's landing sets object_gen, object_seq and object_span_base_gen (the base that PUT was
given, dcache_put_now_budgeted); putid_fill() leaves base_gen alone for a whole object, as dcache_object_of() does; the
members' check accepts a record whose base is the current row. The row here has no span. report* and read* RED on 512497048c74.

The -failed forms run the second PUT's failure path (dcache_flush_keep) first.

report-uncond: the mirror case, no other mount: an object merged on a row is not sent unconditional because a\nlater whole-chunk write() made the entry so.\n\nusage: test_k500_base_label.py [report|report-failed|report-uncond|read|read-failed|read-landed]   (all without an argument)"""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
ns = {'__file__': str(root / 'tests/test_k485_unreported_base.py'), '__name__': 'k485'}
text = (root / 'tests/test_k485_unreported_base.py').read_text()
exec(text.split('\nFORGET = ')[0], ns)
fn, write = ns['fn'], (root / 'src/client/write.c').read_text()

MAIN = r'''
int main(int argc, char **argv) {
    int uncond = argc > 1 && !strcmp(argv[1], "report-uncond"); /* a whole-chunk write() instead of B */
    int rd = argc > 1 && !strncmp(argv[1], "read", 4);
    int failed = argc > 1 && strstr(argv[1], "failed"); /* the second PUT failed, not merely still out */
    /* A holds a body read from row 7 ('B') and writes 4 KiB; flush, PUT done: object 100, merged on row 7 */
    fresh(1, 'B', 7);
    uint64_t *no_record = NULL;
    struct dcache_init loaded = { .have_base = 1, .base_gen = 7, .own = &no_record };
    dcache_apply_init(ent, &loaded); /* as the load does it */
    assert(current(ent, 7)); /* control: a body read from row 7 is row 7 */
    app_write(0, 4096, 'P');
    app_write(16384, 4096, 'P'); /* two pieces: a whole object, not a span */
    assert(current(ent, 7)); /* control: the mount's own unpublished writes leave the body current */
    uint8_t *copy;
    uint32_t len, end, off, n;
    uint64_t seq, bg1, bg2;
    struct efs_chunk_entry obs;
    int have = 0;
    assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg1, &seq, &end, &off, &n, &obs, &have) == 1);
    assert(bg1 == 7 && !n);
    free(copy);
    ent->snapshots--;
    ent->object_gen = 100, ent->object_seq = seq, ent->object_span_base_gen = bg1;
    if (uncond) {
        static uint8_t whole[CS];
        assert(dcache_patch_full(7, 0, whole, CS) == 0 && ent->base_gen == EFS_CHUNK_BASE_UNCOND);
        struct efs_chunk_rec rec = {0};
        uint64_t cseq = 0;
        assert(dcache_object_of(7, 0, &rec, &cseq) && rec.chunk_generation == 100);
        printf("report: object 100 (merged on row 7), the entry now UNCOND: sent with base %llx\n",
               (unsigned long long)rec.base_gen);
        free(ent->data);
        return rec.base_gen != 7;
    }
    /* B writes other bytes and close()s: row 9, the members hold 'N' */
    server_gen = 9, fetch_fill = 'N';
    /* A writes again; its second flush has fetched row 9 and not yet PUT (or its PUT failed) */
    app_write(8192, 4096, 'C');
    assert(!current(ent, server_gen)); /* control: before the flush the old body is not current */
    assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg2, &seq, &end, &off, &n, &obs, &have) == 1);
    assert(bg2 == 9 && copy[100] == 'P' && copy[5000] == 'N'); /* the image to be sent is right */
    int bad;
    if (argc > 1 && (!strcmp(argv[1], "read-landed") || !strcmp(argv[1], "read-span"))) { /* the second PUT lands: its image is the body, object 101 */
        ent->object_gen = 101, ent->object_seq = seq, ent->object_span_base_gen = bg2; /* as the PUT notes it */
        assert(dcache_flush_keep(7, 0, copy, len, 1, seq) == 0);
        bad = !(current(ent, 101) && ent->data[5000] == 'N');
        printf("read: after the PUT, body current for object 101: %d, byte 5000 is '%c'\n",
               current(ent, 101), ent->data[5000]);
        /* until that object is reported the row is still 9, and the image was merged from it */
        bad |= !current(ent, 9) || current(ent, 7);
        if (!strcmp(argv[1], "read-span")) { /* B publishes a span of another part: the row stays 9 */
            uint8_t got[4096];
            server_gen = 9;
            assert(efs_dcache_copy(7, 0, 20000, got, sizeof(got)) == 0); /* control: without it the body serves */
            peer_span = 1;
            bad = efs_dcache_copy(7, 0, 20000, got, sizeof(got)) != -1;
            printf("read: B's span on row 9, the body %s\n", bad ? "STILL SERVES, B's bytes are missed" : "is not served");
        }
        free(copy);
        free(ent->data);
        return bad;
    }
    if (failed) { /* the pipeline's own failure path: the chunk dirty again, the window closed */
        assert(dcache_flush_keep(7, 0, copy, len, 0, seq) == 0);
        assert(ent->dirty && ent->object_gen == 100);
    }
    if (rd) {
        int serves = current(ent, server_gen); /* efs_dcache_copy() then returns ent->data */
        bad = serves && ent->data[5000] != 'N';
        printf("read: body current=%d, byte 5000 is '%c', B wrote 'N'\n", serves, ent->data[5000]);
    } else {
        struct efs_chunk_rec rec = {0};
        uint64_t cseq = 0;
        rec.base_gen = dcache_base_gen_of(7, 0, 0); /* the REPORT builder, then report_fill_owned() */
        assert(dcache_object_of(7, 0, &rec, &cseq) && rec.chunk_generation == 100);
        int accepted = rec.base_gen == server_gen;
        bad = accepted;
        printf("report: object 100 (merged on row 7, without B's bytes) sent with base %llu, row is %llu: %s\n",
               (unsigned long long)rec.base_gen, (unsigned long long)server_gen,
               accepted ? "ACCEPTED, B's bytes are gone" : "refused");
    }
    free(copy);
    free(ent->data);
    return bad;
}
'''

ns['CASES'] = ns['CASES'][:ns['CASES'].index('int main(')] + MAIN
k274 = ns['ns'] # the K274 harness K485 builds on
base_program = ns['program']


def program(source):
    text = base_program(source)
    spans = 'o->ndelta = 1;\n    o->deltas[0].generation = 8; o->deltas[0].off = 4096; o->deltas[0].len = 4096;'
    assert text.count(spans) == 1
    text = text.replace(spans, 'o->ndelta = peer_span;') # efs_dcache_copy() takes the whole body only for a row without spans
    extra = 'static uint64_t put_win_mark(void) { return 0; }\n' # K473: no upload window here
    extra += ''.join(fn(source, n) + '\n' for n in (
        'rec_ticket', 'dcache_unpublished', 'dcache_image_current', 'dcache_range_covered', 'dcache_look', 'dcache_base_gen_of', 'dcache_object_of', 'dcache_flush_keep'))
    a = source.index('\nint efs_dcache_copy(') + 1 # the read itself; fn() takes static functions only
    extra += source[a:source.index('\n}', a) + 2] + '\n'
    at = text.index('int main(')
    extra += '''static int current(const struct dcache_ent *e, uint64_t g) { /* the map names row g, no span */
    struct efs_chunk_entry m = {.generation = g};
    return dcache_image_current(e, &m);
}
'''
    return 'static int peer_span;\n' + text[:at] + extra + text[at:]


k274['program'] = program
bad = 0
with tempfile.TemporaryDirectory(prefix='efs-k500-') as d:
    exe = Path(d) / 'test'
    k274['run'](write, Path(d), 'test', quiet=True) # compiles; its own exit is that of no argument
    for case in sys.argv[1:] or ['report', 'report-failed', 'report-uncond', 'read', 'read-failed', 'read-landed', 'read-span']:
        r = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=60)
        print(r.stdout.strip() or r.stderr[-800:])
        print('K500 %s: %s' % (case, 'PASS' if r.returncode == 0 else 'FAIL (rc=%d)' % r.returncode))
        bad |= r.returncode != 0
sys.exit(bad)
