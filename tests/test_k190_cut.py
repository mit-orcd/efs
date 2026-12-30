#!/usr/bin/env python3
"""K190 rule 1: what a REPORT proposes after the leader refused some of its records.

Compiles the real functions of src/server/raft_host.c: the per-group batch (push buffers, finish proposes in entries
of HOST_PUB_BATCH_N records), the cut (nothing from the unit holding the first refused record past the file's size on,
claims lowered to the kept records' written end; a refusal the size covers cuts nothing), the narrowed claim (a plain
record the file's size covers claims no more than it) and the placement of what is left. The narrowed claim is run
through host_report_once's own statements between the pack and the proposals, so a source without it fails on the size
the file would show. The proposals, the append state, the row and the size reads are stubs.
"""
import os, shlex, subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')


def part(a, b):
    i = s.index(a)
    return s[i:s.index(b, i)]


def line(a):
    """A #define with its continuation lines."""
    i = s.index('\n' + a) + 1
    j = i
    while True:
        j = s.index('\n', j)
        if s[j - 1] != '\\':
            return s[i:j + 1]
        j += 1


def fn(head):
    i = s.index(head)
    return s[i:s.index('\n}', i) + 2] + '\n'


macros = ''.join(line('#define ' + m + ' ') for m in (
    'HOST_NGROUPS', 'HOST_PUBLISH_LEN', 'HOST_REPORT_PREFIX_LEN', 'HOST_PUB_BATCH_N', 'HOST_REPORT_TICKET_LEN',
    'HOST_REPORT_REC_LEN', 'HOST_REPORT_APPEND_PUB_LEN', 'HOST_REPORT_APPEND_LEN'))
codec = ''.join(fn(f'static {t} {n}(') for t, n in (
    ('void', 'wr32be'), ('uint32_t', 'rd32be'), ('void', 'wr64be'), ('uint64_t', 'rd64be')))
batch = part('struct host_pub_batch {', '/* Close only our hold') + fn('static int host_pub_batch_finish(')
# The optional REPORT+append co-commit is test_report_append_join.py's; here no entry is joined.
batch = batch.replace(fn('static int host_report_append_pack('),
                      'static int host_report_append_pack(struct efs_raft_host *h, const uint8_t *entry, uint32_t len,\n'
                      '                                   uint8_t group, uint8_t *out)\n'
                      '{ (void)h; (void)entry; (void)len; (void)group; (void)out; return 0; }\n')
unit = part('struct host_pub_unit {', '\n/* ')
idx = part('struct host_idx_ref {', '\n};') + '\n};\n'
cut = part('/* ---- K190: a REPORT raises no file', "/* The default export's chunk size")
once = fn('static void host_report_once(')
last = 'host_pub_cut_lose(&cut, u->ino, rd32be(u->cmd[j] + 9), UINT64_MAX);\n'
a = once.index(last) + len(last)
before_propose = once[a:once.index('#if EFS_FAULTS\n        efs_ino_t paused', a)]
b = once.index('int prc = cut.rc', a)
propose_gate = once[b:once.index('t_fin0 = now_us_();', b)]
has_row = 'const struct efs_meta_row *row;' in unit

code = r'''
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#include "efs/txn.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
''' + macros + r'''
struct efs_raft_host { struct efs_kv *kv; };
#define efs_telemetry_log(level, ...) ((void)snprintf(NULL, 0, __VA_ARGS__))
''' + codec + idx + r'''
static uint64_t now_us_(void) { return 1; }
/* every proposed entry: its record count and the chunk of each record */
static uint32_t entries, entry_n[16], seen_n, seen[8192], fail_at;
static int host_propose(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t len,
                        uint64_t *idx, uint64_t *term, int *hint)
{
    (void)h; (void)group; (void)hint;
    assert(cmd[0] == EFS_MD_CMD_REPORT_PUBLISH && (len - HOST_REPORT_PREFIX_LEN) % HOST_REPORT_REC_LEN == 0);
    struct efs_opid id;
    assert(efs_report_session_unpack(&id, cmd + 1) && id.session_epoch == 7);
    if (fail_at && entries + 1 == fail_at)
        return EFS_ERR_BUSY;
    entry_n[entries] = (len - HOST_REPORT_PREFIX_LEN) / HOST_REPORT_REC_LEN;
    for (uint32_t i = 0; i < entry_n[entries]; i++)
        seen[seen_n++] = rd32be(cmd + HOST_REPORT_PREFIX_LEN + i * HOST_REPORT_REC_LEN + 9);
    *idx = ++entries;
    *term = 1;
    return EFS_OK;
}
static efs_ino_t append_ino;
static uint64_t append_wm;
static int append_rc, append_reads;
int efs_meta_apply_append_state(struct efs_kv *kv, efs_ino_t ino, uint64_t *watermark, uint64_t *frontier,
                                uint32_t *nopen)
{
    (void)kv; (void)frontier;
    append_reads++;
    if (append_rc)
        return append_rc;
    if (ino != append_ino)
        return EFS_ERR_NOT_FOUND;
    *nopen = 1;
    if (watermark)
        *watermark = append_wm;
    return EFS_OK;
}
/* the size the file already has: nothing, unless a case says otherwise */
static uint64_t floor_size, floor_lanes, floor_epoch = 3, floor_gen = 9;
static int floor_rc, floor_reads, row_rc, row_reads;
static const struct efs_meta_row *floor_row;
int efs_meta_apply_size_floor(struct efs_kv *kv, efs_ino_t ino, uint64_t lanes,
                              uint64_t *generation, uint64_t *epoch, uint64_t *size)
{
    (void)kv; (void)ino;
    floor_reads++;
    floor_lanes = lanes;
    *generation = floor_gen; *epoch = floor_epoch; *size = floor_size;
    return floor_rc;
}
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out)
{
    (void)kv; (void)ino;
    row_reads++;
    memset(out, 0, sizeof(*out));
    out->generation = floor_gen; out->content_epoch = floor_epoch;
    return row_rc;
}
int efs_meta_apply_row_floor(struct efs_kv *kv, efs_ino_t ino, const struct efs_meta_row *row,
                             uint64_t lanes, uint64_t *size)
{
    (void)kv; (void)ino;
    floor_reads++;
    floor_row = row;
    floor_lanes = lanes;
    *size = row->base_size > floor_size ? row->base_size : floor_size;
    return floor_rc;
}
''' + batch + unit + r'''
#define CS (128u * 1024u)
#define HAS_ROW ''' + ('1' if has_row else '0') + '\n' + ('#define SET_ROW(u, r) ((u)->row = (r))' if has_row else
                                         '#define SET_ROW(u, r) ((void)(u), (void)(r))') + r'''
static int fail_malloc;
static void *test_malloc(size_t n) { return fail_malloc ? NULL : malloc(n); }
#define malloc test_malloc
''' + cut + r'''
#undef malloc
static struct efs_raft_host host;
static struct efs_opid session = {.client_uuid = {1}, .session_epoch = 7, .seq = 1};
static struct host_pub_batch bat[HOST_NGROUPS];
static struct host_pub_unit *units;
static struct host_pub_cut c;

static void drop_list(struct host_pub_unit **l)
{
    while (*l) { struct host_pub_unit *u = *l; *l = u->next; free(u); }
}
static void reset(void)
{
    for (int i = 0; i < HOST_NGROUPS; i++) {
        host_pub_batch_reset(&bat[i]);
        bat[i].session = &session;
    }
    drop_list(&units);
    free(c.v);
    memset(&c, 0, sizeof(c));
    append_ino = 0; append_rc = 0; entries = seen_n = fail_at = 0;
    floor_size = floor_lanes = 0; floor_epoch = 3; floor_gen = 9; floor_rc = floor_reads = 0;
    row_rc = row_reads = append_reads = 0; floor_row = NULL;
}
static void command(uint8_t *cmd, efs_ino_t ino, uint32_t ci, uint64_t claim)
{
    memset(cmd, 0, HOST_REPORT_REC_LEN);
    wr64be(cmd + 1, ino);
    wr32be(cmd + 9, ci);
    wr64be(cmd + 13, claim);
    wr64be(cmd + HOST_PUB_EPOCH_AT, 3);
    wr64be(cmd + HOST_PUB_INODE_GEN_AT, 9);
}
/* u holds chunk ci, of which the writer wrote len bytes (0 unknown); owed: the size record carries an append end */
static void wrote(struct host_pub_unit *u, uint32_t ci, uint32_t len, uint64_t owed)
{
    struct efs_chunk_rec r = {.chunk_index = ci, .written_len = len};
    struct efs_ino_size_rec size = {.owed_end = owed};
    host_pub_unit_reach(u, &r, &size);
}
/* a packed unit of the n whole chunks from ci0 on; n 1 is a plain record */
static struct host_pub_unit *unit_n(efs_ino_t ino, uint32_t ci0, uint32_t n, uint64_t claim)
{
    struct host_pub_unit *u = calloc(1, sizeof(*u) + (size_t)n * HOST_REPORT_REC_LEN), **t = &units;
    u->ino = ino; u->ci0 = ci0; u->n = n;
    for (uint32_t i = 0; i < n; i++) { command(u->cmd[i], ino, ci0 + i, claim); u->group[i] = (uint8_t)((ci0 + i) & 1); wrote(u, ci0 + i, CS, 0); }
    while (*t) t = &(*t)->next;
    *t = u;
    return u;
}
static void single(efs_ino_t ino, uint32_t ci, uint64_t claim) { unit_n(ino, ci, 1, claim); }
/* a plain record whose chunk's written length is len */
static void part_chunk(efs_ino_t ino, uint32_t ci, uint32_t len, uint64_t owed, uint64_t claim)
{
    struct host_pub_unit *u = unit_n(ino, ci, 1, claim);
    u->far = 0;
    wrote(u, ci, len, owed);
}
static void unit(efs_ino_t ino, uint32_t ci0, uint64_t claim) { unit_n(ino, ci0, 8, claim); }
static void refused(efs_ino_t ino, uint32_t ci) { host_pub_cut_lose(&c, ino, ci, UINT64_MAX); }
/* a refused plain record of which the writer wrote len bytes (0 unknown) */
static void lost(efs_ino_t ino, uint32_t ci, uint32_t len)
{
    struct efs_chunk_rec r = {.chunk_index = ci, .written_len = len};
    struct efs_ino_size_rec size = {0};
    host_pub_cut_lose(&c, ino, ci, host_pub_far(&r, 1, &size));
}
/* records 0..23 of file 10 claiming all of them, but for the refused ones */
static void file_but(uint32_t a, uint32_t b)
{
    for (uint32_t i = 0; i < 24; i++)
        if (i != a && i != b) single(10, i, 24ull * CS);
}
/* 1 when (ino, ci) is still on the units list, with its claim in *claim */
static int packed(efs_ino_t ino, uint32_t ci, uint64_t *claim)
{
    int n = 0;
    for (struct host_pub_unit *u = units; u; u = u->next)
        for (uint32_t i = 0; i < u->n; i++)
            if (u->ino == ino && rd32be(u->cmd[i] + 9) == ci) { *claim = rd64be(u->cmd[i] + 13); n++; }
    assert(n <= 1);
    return n;
}
static void is(efs_ino_t ino, uint32_t from, uint32_t to, uint64_t claim)
{
    for (uint32_t ci = from; ci < to; ci++) {
        uint64_t got = 0;
        assert(packed(ino, ci, &got) && got == claim);
    }
}
static void gone(efs_ino_t ino, uint32_t from, uint32_t to)
{
    for (uint32_t ci = from; ci < to; ci++) { uint64_t got; assert(!packed(ino, ci, &got)); }
}
static void apply(void) { host_pub_cut_apply(&host, &c, &units, CS); }
static uint32_t host_report_chunk_size(struct efs_raft_host *h) { (void)h; return CS; }
/* host_report_once's statements between the pack and the proposals */
static struct efs_report_pubid id0;
static const struct efs_report_pubid *pubid = &id0; /* the REPORT's publication id; NULL: a REPORT without one (K240) */
#define cut c
static void narrow(void)
{
    struct efs_raft_host *h = &host;
''' + before_propose + r'''}
#undef cut
/* host_report_once's statements from the cut's verdict to the proposals */
static int gate_rc, gate_fail_rc;
static const char *gate_phase;
#define cut c
static void gate(void)
{
    int rc = EFS_OK, fail_rc = EFS_OK, bi;
    const char *fail_phase = "";
    ''' + propose_gate + r'''
    gate_rc = rc; gate_phase = fail_phase; gate_fail_rc = fail_rc;
    c.v = NULL; /* freed above */
}
#undef cut
/* the size the file shows once its old size was had and, of the packed records, all but those of chunk lost apply
 * (only: those of that chunk alone) */
static uint64_t shown(uint64_t had, uint32_t chunk, int only)
{
    for (struct host_pub_unit *u = units; u; u = u->next)
        for (uint32_t i = 0; i < u->n; i++)
            if ((rd32be(u->cmd[i] + 9) == chunk) == only && rd64be(u->cmd[i] + 13) > had)
                had = rd64be(u->cmd[i] + 13);
    return had;
}
/* every packed claim still covers its own record's whole chunk */
static void covers(void)
{
    for (struct host_pub_unit *u = units; u; u = u->next)
        for (uint32_t i = 0; i < u->n; i++)
            assert(rd64be(u->cmd[i] + 13) >= (uint64_t)(rd32be(u->cmd[i] + 9) + 1) * CS);
}
/* the file's row as the REPORT cached it, on every unit of file ino */
static struct efs_meta_row cached_row;
static void cached(efs_ino_t ino)
{
    memset(&cached_row, 0, sizeof(cached_row));
    cached_row.generation = 9; cached_row.content_epoch = 3;
    for (struct host_pub_unit *u = units; u; u = u->next)
        if (u->ino == ino)
            SET_ROW(u, &cached_row);
}
/* "ino:ci " of every unit of a list */
static const char *listed(const struct host_pub_unit *u)
{
    static char out[4096];
    out[0] = 0;
    for (; u; u = u->next)
        snprintf(out + strlen(out), sizeof(out) - strlen(out), "%llu:%u ", (unsigned long long)u->ino, u->ci0);
    return out;
}
static const char *batched(void)
{
    static char out[4096];
    out[0] = 0;
    for (int b = 0; b < HOST_NGROUPS; b++)
        for (uint32_t o = 0; o < bat[b].len; o += HOST_REPORT_REC_LEN) {
            uint8_t *cmd = bat[b].buf + HOST_REPORT_PREFIX_LEN + o;
            snprintf(out + strlen(out), sizeof(out) - strlen(out), "%llu:%u ", (unsigned long long)rd64be(cmd + 1),
                     rd32be(cmd + 9));
        }
    return out;
}
int main(void)
{
    uint64_t full = 24ull * CS;

    /* finish proposes entries of HOST_PUB_BATCH_N records, in order; push proposes nothing */
    reset();
    for (uint32_t i = 0; i < 5000; i++) {
        uint8_t cmd[HOST_REPORT_REC_LEN];
        command(cmd, 5, i, 1);
        assert(host_pub_batch_push(&bat[0], 0, cmd, sizeof(cmd)) == EFS_OK);
    }
    int hint = 0;
    assert(!entries && host_pub_batch_finish(&host, &bat[0], &hint) == EFS_OK);
    assert(entries == 3 && entry_n[0] == 2048 && entry_n[1] == 2048 && entry_n[2] == 904 && seen_n == 5000);
    for (uint32_t i = 0; i < 5000; i++)
        assert(seen[i] == i);
    assert(bat[0].nidx == 3 && bat[0].last_idx == 3 && !bat[0].len);
    /* a refused proposal ends the batch */
    reset();
    for (uint32_t i = 0; i < 5000; i++) {
        uint8_t cmd[HOST_REPORT_REC_LEN];
        command(cmd, 5, i, 1);
        assert(host_pub_batch_push(&bat[0], 0, cmd, sizeof(cmd)) == EFS_OK);
    }
    fail_at = 2;
    assert(host_pub_batch_finish(&host, &bat[0], &hint) == EFS_ERR_BUSY && entries == 1 && !bat[0].len);

    /* plain records, chunk 7 refused: nothing from it on, the rest claim 7 chunks; other files keep theirs */
    reset();
    for (uint32_t i = 0; i < 24; i++)
        if (i == 7) refused(10, i); else single(10, i, full);
    single(11, 0, full); single(11, 23, full);
    unit(12, 0, full);
    apply();
    assert(!c.rc);
    is(10, 0, 7, 7ull * CS); gone(10, 7, 24);
    is(11, 0, 1, full); is(11, 23, 24, full); is(12, 0, 8, full);
    /* units of 8, the first lost: every later one goes with it */
    reset();
    for (uint32_t i = 0; i < 8; i++) refused(10, i);
    unit(10, 8, full); unit(10, 16, full);
    apply();
    gone(10, 0, 24);
    /* the unit holding the refused chunk starts below it: the cut moves down to its first chunk */
    reset();
    single(10, 0, full); unit(10, 16, full); refused(10, 22);
    apply();
    gone(10, 16, 24); is(10, 0, 1, CS);
    /* and one drop can move it onto an earlier unit */
    reset();
    single(10, 0, full); unit(10, 8, full); unit(10, 12, full); refused(10, 17);
    apply();
    gone(10, 8, 20); is(10, 0, 1, CS);
    /* a claim below the refused chunk is never raised, and nothing from that chunk on is proposed */
    reset();
    single(10, 1, 4ull * CS); single(10, 3, 4ull * CS); single(10, 8, 4ull * CS); refused(10, 6);
    apply();
    is(10, 1, 2, 4ull * CS); is(10, 3, 4, 4ull * CS); gone(10, 8, 9);
    /* a sparse file, [0, 6.5 chunks) and [8, 10), chunk 8 refused: the claim is 6.5 chunks, not the cut's 8 */
    reset();
    for (uint32_t i = 0; i < 6; i++) single(10, i, 10ull * CS);
    part_chunk(10, 6, CS / 2, 0, 10ull * CS);
    refused(10, 8); single(10, 9, 10ull * CS);
    apply();
    is(10, 0, 7, 6ull * CS + CS / 2); gone(10, 9, 10);
    /* the furthest kept record decides, whatever the order; a unit reaches as far as its furthest record */
    reset();
    part_chunk(10, 5, 100, 0, full); single(10, 2, full); refused(10, 8);
    apply();
    is(10, 2, 3, 5ull * CS + 100); is(10, 5, 6, 5ull * CS + 100);
    reset();
    { struct host_pub_unit *u = unit_n(10, 0, 4, full); u->far = 0; wrote(u, 3, 7, 0); wrote(u, 1, CS, 0); }
    refused(10, 9);
    apply();
    is(10, 0, 4, 3ull * CS + 7);
    /* an end the record does not tell (none sent, or an owed append end, K194) counts the whole chunk */
    reset();
    part_chunk(10, 3, 0, 0, full); refused(10, 8);
    apply();
    is(10, 3, 4, 4ull * CS);
    reset();
    part_chunk(10, 3, 100, 5, full); refused(10, 8);
    apply();
    is(10, 3, 4, 4ull * CS);
    /* an open append reservation keeps claims and records; a failed read of it stops everything */
    reset();
    refused(10, 2); single(10, 9, full); append_ino = 10;
    apply();
    assert(!c.rc);
    is(10, 9, 10, full);
    reset();
    refused(10, 2); single(10, 9, full); append_rc = EFS_ERR_IO;
    apply();
    assert(c.rc == EFS_ERR_IO);
    /* a refusal the file's size covers cuts nothing; the lanes read are those of every record of the file */
    reset();
    file_but(7, 7); lost(10, 7, CS); floor_size = full;
    apply();
    assert(!c.rc && floor_reads == 1 && floor_lanes == (1ull << 24) - 1);
    is(10, 0, 7, full); is(10, 8, 24, full); gone(10, 7, 8);
    /* up to the size and one byte past it, whole chunks and a part */
    reset();
    file_but(7, 7); lost(10, 7, CS); floor_size = 8ull * CS;
    apply();
    is(10, 8, 24, full);
    reset();
    file_but(7, 7); lost(10, 7, CS); floor_size = 8ull * CS - 1;
    apply();
    is(10, 0, 7, 7ull * CS); gone(10, 7, 24);
    reset();
    file_but(7, 7); lost(10, 7, 100); floor_size = 7ull * CS + 100;
    apply();
    is(10, 8, 24, full);
    reset();
    file_but(7, 7); lost(10, 7, 100); floor_size = 7ull * CS + 99;
    apply();
    gone(10, 7, 24);
    /* an end the record does not tell counts the whole chunk */
    reset();
    file_but(7, 7); lost(10, 7, 0); floor_size = 8ull * CS - 1;
    apply();
    gone(10, 7, 24);
    /* two losses, the later one reported first: the one the size covers is passed, the other cuts */
    reset();
    file_but(3, 20); lost(10, 20, CS); lost(10, 3, CS); floor_size = 10ull * CS;
    apply();
    is(10, 0, 3, 20ull * CS); is(10, 4, 20, 20ull * CS); gone(10, 20, 24);
    /* a unit goes with its furthest record, packed or not: units 0..7 and 16..23 kept, 8..15 refused */
    for (uint32_t covered = 0; covered < 2; covered++) {
        struct efs_chunk_rec r[8] = {0};
        struct efs_ino_size_rec size = {0};
        for (uint32_t i = 0; i < 8; i++) { r[i].chunk_index = 8 + i; r[i].written_len = CS; }
        reset();
        unit(10, 0, full); unit(10, 16, full);
        for (uint32_t i = 0; i < 8; i++) host_pub_cut_lose(&c, 10, 8 + i, host_pub_far(r, 8, &size));
        floor_size = 16ull * CS - 1 + covered;
        apply();
        is(10, 0, 8, covered ? full : 8ull * CS);
        if (covered) is(10, 16, 24, full); else gone(10, 16, 24);
    }
    /* the furthest of the records; no size covers an owed append end; without a size record the whole chunk */
    {
        struct efs_chunk_rec r[3] = {{.chunk_index = 4, .written_len = 9}, {.chunk_index = 6, .written_len = 7},
                                     {.chunk_index = 5, .written_len = CS}};
        struct efs_ino_size_rec size = {0};
        assert(host_pub_far(r, 3, &size) == (6ull << 32 | 7));
        assert(host_pub_far(r, 1, NULL) == (4ull << 32 | UINT32_MAX));
        size.owed_end = 1;
        assert(host_pub_far(r, 3, &size) == UINT64_MAX);
    }
    /* the size says nothing once a command is of another epoch or FileID than the one read, or the read fails */
    for (uint32_t why = 0; why < 3; why++) {
        reset();
        file_but(7, 7); lost(10, 7, CS); floor_size = full;
        if (why == 0) floor_epoch = 4;
        if (why == 1) floor_gen = 10;
        if (why == 2) floor_rc = EFS_ERR_IO;
        apply();
        assert(!c.rc);
        is(10, 0, 7, 7ull * CS); gone(10, 7, 24);
    }
    reset();
    file_but(7, 7); lost(10, 7, CS); floor_size = full;
    wr64be(units->next->cmd[0] + HOST_PUB_EPOCH_AT, 4);
    apply();
    gone(10, 7, 24);
    /* one file excused, its neighbour cut */
    reset();
    single(10, 0, full); single(10, 2, full); lost(10, 1, CS); single(11, 0, full); single(11, 2, full); refused(11, 1);
    floor_size = full;
    apply();
    is(10, 0, 1, full); is(10, 2, 3, full); is(11, 0, 1, CS); gone(11, 2, 3);

    /* many files */
    reset();
    for (efs_ino_t f = 100; f < 140; f++) { refused(f, 1); single(f, 0, full); single(f, 2, full); }
    apply();
    for (efs_ino_t f = 100; f < 140; f++) { is(f, 0, 1, CS); gone(f, 2, 3); }

    /* placement: the one-record units go to their group's batch in the REPORT's order, multi-record units stay */
    reset();
    single(20, 9, full); unit(22, 0, full); single(20, 3, full); single(21, 0, full); unit(20, 16, full);
    assert(host_pub_place(&units, bat) == EFS_OK);
    assert(!strcmp(listed(units), "22:0 20:16 "));
    assert(strstr(batched(), "20:9 20:3 ") && strstr(batched(), "21:0 "));
    /* cut, then place: what is batched carries the lowered claim */
    reset();
    single(50, 1, full); single(50, 5, full); refused(50, 3);
    apply();
    assert(host_pub_place(&units, bat) == EFS_OK && !units && !strcmp(batched(), "50:1 "));
    assert(rd64be(bat[1].len ? bat[1].buf + HOST_REPORT_PREFIX_LEN + 13 : bat[0].buf + HOST_REPORT_PREFIX_LEN + 13) ==
           2ull * CS);
    /* the narrowed claim: a 4-chunk file, chunk 0 rewritten and chunk 5 written, both records claiming 6 chunks.
     * While only the rewrite is applied the file keeps its size (a claim of 6 chunks there shows chunk 5 unwritten:
     * read() answers zeros) */
    reset();
    single(60, 0, 6ull * CS); single(60, 5, 6ull * CS); floor_size = 4ull * CS;
    narrow();
    assert(shown(4ull * CS, 0, 1) == 4ull * CS);
    assert(shown(4ull * CS, 5, 0) == 4ull * CS); /* the record past the size lost at apply */
    assert(shown(4ull * CS, 5, 1) == 6ull * CS && shown(4ull * CS, UINT32_MAX, 0) == 6ull * CS);
    covers();
    /* of a 4-chunk file, plain records inside it claim 4 chunks, one past it keeps its claim; the floor is read over
     * the lanes of the file's own records (chunk 69 is lane 5) and the cached row is not read again */
    reset();
    single(60, 0, 100ull * CS); single(60, 69, 100ull * CS); single(60, 3, 100ull * CS); single(61, 7, 100ull * CS);
    floor_size = 4ull * CS; cached(60);
    narrow();
    is(60, 0, 1, floor_size); is(60, 3, 4, floor_size); is(60, 69, 70, 100ull * CS); is(61, 7, 8, 100ull * CS);
    assert(floor_reads == 1 && floor_lanes == (1ull << 0 | 1ull << 3 | 1ull << 5));
    assert(append_reads == 1 && (!HAS_ROW || (!row_reads && floor_row == &cached_row)));
    /* the floor starts from the size of the row the REPORT cached, not of one read again */
    reset();
    single(60, 0, full); single(60, 5, full); cached(60); cached_row.base_size = 4ull * CS;
    narrow();
    is(60, 0, 1, 4ull * CS); is(60, 5, 6, full);
    /* a file the REPORT caches no row of is read once. A cached row of another epoch or FileID than the command's
     * leaves the claims: a guard, since the pack checks each record against this row and the apply is what refuses a
     * record whose file changed since */
    reset();
    single(60, 0, full); single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    is(60, 0, 1, floor_size); assert(row_reads == 1);
    for (uint32_t why = 0; why < 2 && HAS_ROW; why++) {
        reset();
        single(60, 0, full); single(60, 5, full); floor_size = 4ull * CS; cached(60);
        if (why) cached_row.generation = 10; else cached_row.content_epoch = 4;
        narrow();
        is(60, 0, 1, full); is(60, 5, 6, full);
    }
    /* a floor below the size the file really has (4 chunks, the lane of chunk 3 not read as far): only less is
     * lowered, and no claim goes below its own record */
    reset();
    single(60, 0, 6ull * CS); single(60, 3, 6ull * CS); single(60, 5, 6ull * CS); floor_size = 2ull * CS;
    narrow();
    is(60, 0, 1, floor_size); is(60, 3, 4, 6ull * CS); is(60, 5, 6, 6ull * CS);
    covers();
    assert(shown(4ull * CS, UINT32_MAX, 0) == 6ull * CS);
    /* a file's units need not be adjacent: another file's records between them, and its multi-record unit last */
    reset();
    single(60, 0, full); single(61, 0, full); single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    is(60, 0, 1, floor_size); is(61, 0, 1, full); is(60, 5, 6, full);
    reset();
    single(60, 0, 30ull * CS); single(61, 0, 30ull * CS); single(61, 29, 30ull * CS); unit(60, 20, 30ull * CS);
    floor_size = 10ull * CS;
    narrow();
    is(60, 0, 1, floor_size); is(60, 20, 28, 30ull * CS); is(61, 0, 1, floor_size); is(61, 29, 30, 30ull * CS);
    /* a unit of four chunks with one record left, that of chunk 2, publishes as a plain record and counts as one */
    reset();
    { struct host_pub_unit *u = unit_n(60, 2, 1, full); u->ci0 = 0; }
    single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    is(60, 2, 3, floor_size); is(60, 5, 6, full);
    assert(floor_lanes == (1ull << 2 | 1ull << 5));
    /* ending at the size is inside it; one byte past, or an end the record does not tell, is past it */
    for (uint32_t why = 0; why < 3; why++) {
        reset();
        part_chunk(60, 3, why == 2 ? 0 : 100 + why, 0, full); single(60, 5, full); floor_size = 3ull * CS + 100;
        narrow();
        is(60, 3, 4, why ? full : floor_size); is(60, 5, 6, full);
    }
    /* a claim is never raised */
    reset();
    single(60, 0, CS); single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    is(60, 0, 1, CS);
    /* left whole: a multi-record unit, while its plain neighbour is lowered */
    reset();
    unit(60, 0, 30ull * CS); single(60, 9, 30ull * CS); single(60, 29, 30ull * CS); floor_size = 10ull * CS;
    narrow();
    is(60, 0, 8, 30ull * CS); is(60, 9, 10, floor_size); is(60, 29, 30, 30ull * CS);
    /* left whole: no record past the size, so no other record would carry the claim, or none inside it (a sequential
     * writer): the append state is not read. A file's one unit: nothing is read */
    reset();
    single(60, 0, full); single(60, 1, full); floor_size = 4ull * CS;
    narrow();
    is(60, 0, 2, full); assert(!append_reads);
    reset();
    single(60, 4, full); single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    is(60, 4, 6, full); assert(append_reads == 1); /* K190 D: both past the size, so one set (below) */
    reset();
    single(60, 0, full); single(61, 5, full); floor_size = 4ull * CS;
    narrow();
    is(60, 0, 1, full); is(61, 5, 6, full); assert(!floor_reads && !row_reads);
    /* each file by its own records: the one with none past the size is not lowered by its neighbour's */
    reset();
    single(60, 0, full); single(60, 1, full); single(61, 0, full); single(61, 5, full); floor_size = 4ull * CS;
    narrow();
    is(60, 0, 2, full); is(61, 0, 1, floor_size); is(61, 5, 6, full);
    /* K190 D: two units past the size are one set: kept as units, next to each other, in chunk order, where the first
     * stood; the plain record inside the size is lowered and goes to the batch; one past the size alone is as before */
    reset();
    single(60, 5, full); single(61, 0, full); single(60, 4, full); single(60, 0, full); floor_size = 4ull * CS;
    narrow();
    {
        struct host_pub_unit *u = units;
        assert(u && u->ino == 60 && u->ci0 == 4 && u->keep);
        u = u->next; assert(u && u->ino == 60 && u->ci0 == 5 && u->keep);
        u = u->next; assert(u && u->ino == 61 && u->ci0 == 0 && !u->keep);
        u = u->next; assert(u && u->ino == 60 && u->ci0 == 0 && !u->keep);
        assert(!u->next);
        is(60, 0, 1, floor_size); is(60, 4, 6, full); is(61, 0, 1, full);
        assert(host_pub_place(&units, bat) == EFS_OK); /* the kept ones stay: the batches take the others */
        assert(units && units->ci0 == 4 && units->next && units->next->ci0 == 5 && !units->next->next);
    }
    reset();
    single(60, 4, full); single(60, 0, full); floor_size = 4ull * CS;
    narrow();
    assert(units && !units->keep && !units->next->keep); /* one past the size: a plain record, claim kept */
    is(60, 4, 5, full);
    /* K240: without a publication id two records past the size cannot be a set: refused whole, nothing kept */
    reset();
    single(60, 4, full); single(60, 5, full); floor_size = 4ull * CS;
    pubid = NULL;
    narrow();
    assert(c.rc == EFS_ERR_INVAL);
    for (struct host_pub_unit *u = units; u; u = u->next) assert(!u->keep);
    pubid = &id0;
    c.rc = EFS_OK;
    reset();
    single(60, 4, full); single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    assert(c.rc == EFS_OK && units && units->keep && units->next && units->next->keep); /* with an id: one set */
    /* a multi-record unit past the size and a plain one past it are one set too, plain first when its chunk is */
    reset();
    unit(60, 8, full); single(60, 2, full); floor_size = 1ull * CS;
    narrow();
    assert(units && units->ci0 == 2 && units->keep && units->next && units->next->ci0 == 8 && units->next->keep);
    /* no set: an owed append end, an open reservation, another epoch than the row's */
    reset();
    single(60, 4, full); single(60, 5, full); floor_size = 4ull * CS; append_ino = 60; append_rc = EFS_OK;
    narrow();
    assert(!units->keep && !units->next->keep);
    reset();
    part_chunk(60, 4, 100, 1, full); single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    assert(!units->keep && !units->next->keep);
    reset();
    single(60, 4, full); single(60, 5, full); floor_size = 4ull * CS; floor_epoch = 4;
    narrow();
    assert(!units->keep && !units->next->keep);
    /* left whole: an owed append end on either record, an open reservation or its read failing, an unread size or row,
     * and a command of another epoch or FileID than the row read */
    for (uint32_t why = 0; why < 9; why++) {
        reset();
        floor_size = 4ull * CS;
        part_chunk(60, 0, CS, why == 0, full);
        part_chunk(60, 5, CS, why == 1, full);
        if (why == 2) append_ino = 60;
        if (why == 3) append_rc = EFS_ERR_IO;
        if (why == 4) floor_rc = EFS_ERR_IO;
        if (why == 5) row_rc = EFS_ERR_IO;
        if (why == 6) floor_epoch = 4;
        if (why == 7) floor_gen = 10;
        narrow();
        is(60, 0, 1, why == 8 ? floor_size : full); is(60, 5, 6, full);
    }
    /* no memory for the by-file list: the call answers ENOMEM before it reads or lowers anything, and the REPORT
     * batches nothing */
    reset();
    single(60, 0, full); single(60, 5, full); floor_size = 4ull * CS;
    fail_malloc = 1;
    narrow();
    fail_malloc = 0;
    assert(c.rc == EFS_ERR_NOMEM && !floor_reads);
    is(60, 0, 1, full); is(60, 5, 6, full);
    gate();
    assert(gate_rc == EFS_ERR_NOMEM && gate_fail_rc == EFS_ERR_NOMEM && !strcmp(gate_phase, "size-cut"));
    assert(!batched()[0] && !entries);
    reset();
    single(60, 0, full); single(60, 5, full); floor_size = 4ull * CS;
    narrow();
    gate();
    assert(gate_rc == EFS_OK && strstr(batched(), "60:0 ") && strstr(batched(), "60:5 "));
    /* K338: a one-record unit on a lane in the other group than its inode, claiming past an open reservation's watermark,
     * is kept as a pinned set; no other unit is touched, and the cursor is read once per file */
    {
        efs_ino_t ino = 12;
        uint8_t ig = efs_raft_shard_group(efs_kv_inode_shard(ino)), other = ig ^ 2; /* groups are 0 and 2 */
        uint32_t odd = 1;
        struct host_pub_unit *u;

        reset();
        append_ino = ino; append_wm = 4 * CS;
        single(ino, odd, 6 * CS); single(ino, odd + 2, 6 * CS); single(ino, 4, 6 * CS); unit_n(ino, 20, 3, 6 * CS);
        for (u = units; u; u = u->next)
            for (uint32_t i = 0; i < u->n; i++)
                u->group[i] = other;
        units->next->next->group[0] = ig; /* the third record's lane is in the inode's group */
        assert(host_pub_reserved(&host, units, 1) == EFS_OK && append_reads == 1);
        assert(units->keep && units->next->keep && !units->next->next->keep && !units->next->next->next->keep);
        /* a claim at the watermark, or below it, is no claim past it */
        reset();
        append_ino = ino; append_wm = 4 * CS;
        single(ino, odd, 4 * CS); single(ino, odd + 2, 3 * CS); units->group[0] = units->next->group[0] = other;
        assert(host_pub_reserved(&host, units, 1) == EFS_OK && !units->keep && !units->next->keep);
        /* no open row: publish as before; another file's row does not count */
        reset();
        single(ino, odd, 6 * CS); units->group[0] = other;
        assert(host_pub_reserved(&host, units, 1) == EFS_OK && !units->keep);
        reset();
        append_ino = ino + 1; append_wm = 0;
        single(ino, odd, 6 * CS); units->group[0] = other;
        assert(host_pub_reserved(&host, units, 1) == EFS_OK && !units->keep);
        /* a REPORT without a publication id cannot make the set: refused, nothing is marked */
        reset();
        append_ino = ino; append_wm = 4 * CS;
        single(ino, odd, 6 * CS); units->group[0] = other;
        assert(host_pub_reserved(&host, units, 0) == EFS_ERR_INVAL && !units->keep);
        /* a failed cursor read is the REPORT's error, never a plain publication */
        reset();
        append_ino = ino; append_rc = EFS_ERR_BUSY;
        single(ino, odd, 6 * CS); units->group[0] = other;
        assert(host_pub_reserved(&host, units, 1) == EFS_ERR_BUSY && !units->keep);
        reset();
    }
    reset();
    puts("K190 cut: batch entries, cut from the first refused unit past the size, claims lowered, placement, narrowed claim PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k190-cut-') as work:
    path = Path(work) / 'test.c'
    path.write_text(code)
    binary = path.with_suffix('')
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + ['-std=gnu11', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function'] + cflags() +
                   ['-I' + str(root / 'include'), str(path), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
