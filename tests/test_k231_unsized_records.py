#!/usr/bin/env python3
"""K231 unit: a chunk record never leaves a client without its file's size record.

Executes the production report_hold_unsized (and report_hold_file under it) over the records of a REPORT: a file whose
size record could not be built has its records held for a later REPORT, and every other file's records go. The three
ways to lack a size record are one function's case each: no staged row for a dirty inode, the repair list full, GETATTR
failing with anything but NOT_FOUND. NOT_FOUND (the file is gone, the member skips its records) ships them. The source
checks pin the wiring in report_dirty_ino_run: a dirty inode without a row goes to the repair list when it has chunk records,
NOT_FOUND is noted, and the hold runs before both claims (the first build and the rebuilt REPORT)."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K231_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^(?:static )?[a-z][^\n;]*\b' + name + r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2]


# wiring of the builder
body = src[src.index('report_dirty_ino_run(efs_ino_t only_ino'):]
assert 'report_repair_add(repair, &n_repair, ds.ino_keys[i])' in body, 'a dirty inode without a row goes to the repair list'
assert 'report_repair_add(repair, &n_repair, cino)' in body, 'a chunk-only inode without a row goes there once'
assert 'repair[n_repair++]' not in body, 'every entry goes through report_repair_add'
assert 'grc == EFS_ERR_NOT_FOUND' in body and 'gone[n_gone++]' in body, 'NOT_FOUND is noted'
calls = [m.start() for m in re.finditer(r'report_hold_unsized\(crecs, cseq, &cn, irecs, in, gone, n_gone', body)]
claims = [m.start() for m in re.finditer(r'= report_claim_sizes\(crecs, cseq, &cn, irecs', body)]
assert len(calls) == len(claims) == 2 and all(c < k and k - c < 200 for c, k in zip(calls, claims)), (calls, claims)

# what a sync caller gets: at most one more round with records held for want of a size record, then EIO (ENOSPC for a full
# quota), never EBUSY; the ordinary held-unit wait is unchanged
done = src[src.index('static int report_dirty_ino_complete('):]
done = done[:done.index('\n}\n')]
assert 'rc == EFS_ERR_AGAIN && t_report_unsized && unsized_rounds++' in done, 'one round with unsized files, then the end'
assert 'unsized_end || t_report_unsized ? EFS_ERR_IO : EFS_ERR_BUSY' in done, 'EIO for unsized, EBUSY for the unit wait'
assert '(rc == EFS_ERR_BUSY || rc == EFS_ERR_IO) &&' in done, 'a refused byte is still ENOSPC'
hold = fn('report_hold_file')
a = src.index('static int report_ino_cmp')
hold += src[a:src.index('\n}', a) + 2] + '\n' + fn('report_hold_unsized')
repair_add = fn('report_repair_add')
code = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct report_held {efs_ino_t ino; uint32_t ci; int gone; int first;};
struct unit_sent {efs_ino_t ino; uint32_t lo, hi;};
''' + '#define EFS_REPORT_REPAIR_MAX 8\n' + repair_add + hold + r'''
#define REC(i, c) (struct efs_chunk_rec){.ino = (i), .chunk_index = (c)}
static void run(const char *what, const efs_ino_t *sized, uint32_t in, const efs_ino_t *gone, uint32_t ngone,
                const efs_ino_t *left, uint32_t nleft, const efs_ino_t *held_inos, const uint32_t *held_ci,
                uint32_t nheld_want, uint32_t nfiles)
{
    /* files 7 (chunks 0, 1), 9 (chunk 0), 11 (chunk 2): records interleaved, sequence numbers follow them */
    struct efs_chunk_rec c[5] = {REC(7, 0), REC(9, 0), REC(7, 1), REC(11, 2), REC(9, 1)};
    uint64_t seq[5];
    for (int k = 0; k < 5; k++)
        seq[k] = c[k].ino * 1000 + c[k].chunk_index; /* each sequence number names its record */
    struct efs_ino_size_rec ir[4];
    memset(ir, 0, sizeof(ir));
    for (uint32_t k = 0; k < in; k++)
        ir[k].ino = sized[k];
    struct unit_sent u[3] = {{.ino = 7, .lo = 0, .hi = 1}, {.ino = 9, .lo = 0, .hi = 1}, {.ino = 11, .lo = 2, .hi = 2}};
    uint32_t n = 5, nu = 3, nh = 0;
    struct report_held *held = NULL;
    uint32_t files = report_hold_unsized(c, seq, &n, ir, in, gone, ngone, u, &nu, &held, &nh);
    if (n != nleft || nh != nheld_want) {
        fprintf(stderr, "K231 case %s: %u records left (want %u), %u held (want %u)\n", what, n, nleft, nh, nheld_want);
        abort();
    }
    for (uint32_t k = 0; k < nleft; k++) {
        assert(c[k].ino == left[k]);
        assert(seq[k] == c[k].ino * 1000 + c[k].chunk_index); /* the sequence number stayed with its record */
    }
    /* the held records are those of the held files, in the order the REPORT had them: file 7 chunks 0, 1; 9: 0, 1; 11: 2 */
    for (uint32_t k = 0; k < nh; k++) {
        assert(held[k].ino == held_inos[k]);
        assert(held[k].ci == held_ci[k]);
    }
    assert(files == nfiles);
    for (uint32_t k = 0; k < nu; k++)  /* a held file's units stay pending: they do not travel */
        for (uint32_t h = 0; h < nh; h++)
            assert(u[k].ino != held[h].ino);
    free(held);
    printf("K231 case %s: PASS\n", what);
}

int main(void)
{
    efs_ino_t all[3] = {7, 9, 11};
    efs_ino_t l_no7[3] = {9, 11, 9}, h7[2] = {7, 7};
    /* no staged row (or the repair list full, or GETATTR failing): 7 has no size record */
    efs_ino_t sized_no7[2] = {9, 11};
    uint32_t ci7[2] = {0, 1};
    run("no-row/list-full/getattr-failed", sized_no7, 2, NULL, 0, l_no7, 3, h7, ci7, 2, 1);
    /* GETATTR said NOT_FOUND: the file is gone, its records ship and the member skips them */
    efs_ino_t gone7[1] = {7}, l_all[5] = {7, 9, 7, 11, 9};
    run("not-found-ships", sized_no7, 2, gone7, 1, l_all, 5, NULL, NULL, 0, 0);
    /* every file sized: nothing held */
    run("all-sized", all, 3, NULL, 0, l_all, 5, NULL, NULL, 0, 0);
    /* nothing sized (an empty size list): every file with records is held, the REPORT carries none */
    efs_ino_t h_all[5] = {7, 7, 9, 9, 11};
    uint32_t ci_all[5] = {0, 1, 0, 1, 2};
    run("none-sized", NULL, 0, NULL, 0, NULL, 0, h_all, ci_all, 5, 3);
    /* a file's NOT_FOUND does not excuse another's missing size record */
    efs_ino_t sized_11[1] = {11}, l_11_7[3] = {7, 7, 11}, h9[2] = {9, 9};
    uint32_t ci9[2] = {0, 1};
    run("not-found-is-per-file", sized_11, 1, gone7, 1, l_11_7, 3, h9, ci9, 2, 1);
    /* the repair list holds one entry per file: a file with 10 chunk records takes one place, not all 8 */
    {
        efs_ino_t list[EFS_REPORT_REPAIR_MAX];
        uint32_t n = 0;
        for (int k = 0; k < 10; k++)
            assert(report_repair_add(list, &n, 7) && n == 1);
        for (efs_ino_t i = 100; i < 107; i++)
            assert(report_repair_add(list, &n, i));
        assert(n == EFS_REPORT_REPAIR_MAX && report_repair_add(list, &n, 7)); /* already in: still true when full */
        assert(!report_repair_add(list, &n, 999) && n == EFS_REPORT_REPAIR_MAX); /* a ninth file is refused */
        puts("K231 case repair-list-one-entry-per-file: PASS");
    }
    puts("K231 unsized records: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k231-unsized-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-pthread', '-I' + str(root / 'include'), str(p), '-o', str(Path(d) / 'test')], check=True)
    subprocess.run(wrap() + [str(Path(d) / 'test')], check=True)
