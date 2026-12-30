#!/usr/bin/env python3
"""K194 unit: which files a REPORT resolves appends for, and what it answers.

Runs the real host_report_file_held, host_report_resolve and host_size_claim of raft_host.c over scripted tickets,
append cursors and completion verdicts. In a round answered STALE a file with an open append is resolved only when every
record of it in the request is published (its ticket says so); a file whose appends only await barrier retirement is
resolved without that read; any step that fails answers BUSY, so that STALE says the pass ran and the identical resend
runs it again. In an OK round every file is resolved and a failure answers itself. A size record without a chunk record
resolves nothing, and there is no limit on the number of files.
K211: host_pub_pack over the same scripted tickets: the apply that publishes a record (mapping and PUBLISHED ticket in
one batch, a unit's RESOLVE under a resend) may land between its two reads; the record is then held, not PROTO (which
the mount reports as fsync() EIO). A rejected ticket is STALE at the first read and PROTO at the second; a failed first read is itself. The
test-only hook that forces that race (host_fault_pub_race_hold/release) is released only by a pack of the held unit's
file and waits holding no mutex. The source mutants at the end must each fail.
Usage: test_k194_report_resolve.py (a few seconds)."""
import os, re, shlex, subprocess, tempfile
from pathlib import Path
import csrc

root = Path(__file__).resolve().parents[1]
source = csrc.module('raft_host')
race_state = re.search(r'^static struct \{ pthread_mutex_t mu; int held;.*?PTHREAD_MUTEX_INITIALIZER \};\n', source,
                       re.M | re.S).group(0)


def cut(name):
    m = re.search(r'^static [^\n;(]*\b' + name + r'\(', source, re.M)
    assert m, name
    return source[m.start():source.index('\n}', m.end()) + 2] + '\n'


code = r'''
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/put_ticket.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
struct efs_raft_host { struct efs_kv *kv; };
static struct { const char *phase; } host_report_note;
static const char *host_resolve_why;
#define efs_telemetry_log(...) ((void)0)
#define FILES 64
/* per inode: the append cursor, one ticket state per chunk, and what completion answers */
static struct file { int state_rc; uint64_t watermark; uint32_t open; int ticket_rc[4], published[4], done_rc, done; } f[FILES];
static int held_reads; static uint8_t last_covered;
static __thread int host_pub_unit_active;
static __thread efs_ino_t host_pub_unit_ino;
''' + race_state + r'''static int fins, race_probe, probes;
static uint32_t fin_coord;
static struct efs_txid fin_t;
static void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t, const struct efs_txn_parts *p, uint32_t coord,
                         int flags)
{ (void)h; (void)p; (void)flags; fins++; fin_t = *t; fin_coord = coord; }
/* K211: what host_pub_pack_inner finds: the length it packs (0: the mapping already names the object) and what the
 * ticket reads from then on (late_state 0: unchanged) */
static struct { uint32_t len, late_state; int late_rc, calls; } inner;
static int read_rc; static uint32_t read_state;
static struct { uint32_t state; int rc; } first; /* what the next pack's first ticket read answers (0: as f says) */
static int host_report_ticket(const struct efs_chunk_rec *r, const struct efs_opid *s, struct efs_meta_pub *t)
{ assert(s && s->session_epoch == 3); memset(t, 0, sizeof(*t)); t->ino = r->ino; t->chunk_index = r->chunk_index; return f[r->ino].ticket_rc[r->chunk_index]; }
int efs_put_ticket_from_pub(const struct efs_meta_pub *p, struct efs_put_ticket *t)
{ memset(t, 0, sizeof(*t)); t->ino = p->ino; t->ci = p->chunk_index; return EFS_OK; }
int efs_put_ticket_state(struct efs_kv *kv, const struct efs_put_ticket *t, uint32_t *state)
{ (void)kv; held_reads++;
  if (race_probe) { assert(!pthread_mutex_trylock(&host_pub_race.mu)); pthread_mutex_unlock(&host_pub_race.mu); probes++; }
  *state = read_state ? read_state : f[t->ino].published[t->ci] ? EFS_PUT_TICKET_PUBLISHED : EFS_PUT_TICKET_ADMITTED; return read_rc; }
int efs_meta_apply_append_state(struct efs_kv *kv, efs_ino_t ino, uint64_t *wm, uint64_t *frontier, uint32_t *open)
{ (void)kv; assert(ino < FILES && !frontier); *wm = f[ino].watermark; *open = f[ino].open; return f[ino].state_rc; }
static int host_resolve_caught_up(struct efs_raft_host *h, const struct efs_ino_size_rec *size, const struct efs_opid *s, int *hint, uint8_t covered)
{last_covered=covered; (void)h; (void)hint; assert(s && s->session_epoch == 3); f[size->ino].done++; return f[size->ino].done_rc; }
#define efs_raft_shard_group(shard) 0
#define efs_kv_lane_shard(ino, lane) ((void)(lane), 0u)
#define host_hosts(h, group) 1
#define host_read_index(h, group, hint) EFS_OK
#define host_pub_stale_note(why, rec, a, b) ((void)(state))
#define HOST_PUB_F_REJECT_GONE 1u
static int pack_report_rec(uint8_t *cmd, uint32_t *clen, const struct efs_meta_pub *t, uint32_t flags)
{ (void)cmd; (void)t; (void)flags; *clen = 1; return EFS_OK; }
static int host_pub_pack_inner(struct efs_raft_host *h, const struct efs_chunk_rec *rec,
                               const struct efs_ino_size_rec *size, int *hint, int skip_ri,
                               struct efs_meta_row *cached, const struct efs_opid *session, int activate,
                               const struct efs_meta_pub *t, uint8_t *cmd, uint32_t *clen, uint8_t *lg_out)
{
    (void)h; (void)rec; (void)size; (void)hint; (void)skip_ri; (void)cached; (void)session; (void)activate; (void)t; (void)cmd; (void)lg_out;
    inner.calls++; *clen = inner.len; read_state = inner.late_state; read_rc = inner.late_rc;
    return EFS_OK;
}
''' + cut('host_pub_pack') + cut('host_fault_pub_race_hold') + cut('host_fault_pub_race_release') + cut('host_size_claim') + cut('host_report_file_held') + cut('host_report_resolve') + r'''
static struct efs_raft_host h;
static struct efs_opid me = {.session_epoch = 3};
static struct efs_chunk_rec recs[FILES];
static struct efs_ino_size_rec irecs[FILES];
static uint32_t nr, ni;
static void reset(void) { memset(f, 0, sizeof(f)); nr = ni = 0; held_reads = 0; host_report_note.phase = "wait"; }
static void file(efs_ino_t ino, uint32_t open) { f[ino].open = open; f[ino].watermark = 4096; irecs[ni++] = (struct efs_ino_size_rec){.ino = ino, .size = 8192}; }
static void rec(efs_ino_t ino, uint32_t ci, int published)
{ f[ino].published[ci] = published; recs[nr++] = (struct efs_chunk_rec){.ino = ino, .chunk_index = ci}; }
static int pack(uint32_t len, uint32_t late_state, int late_rc, uint32_t *clen)
{
    struct efs_chunk_rec r = {.ino = 1};
    uint8_t cmd[8];
    int hint = -1;
    memset(&inner, 0, sizeof(inner)); inner.len = len; inner.late_state = late_state; inner.late_rc = late_rc;
    read_state = first.state; read_rc = first.rc; held_reads = 0;
    memset(&first, 0, sizeof(first));
    return host_pub_pack(&h, &r, NULL, &hint, 0, NULL, &me, 0, cmd, clen, NULL);
}
/* K211: the hook of tests/test_k211_pack_apply_race.py holds one unit of file 7. */
static void race(const char *gate)
{
    struct efs_txid t;
    struct efs_txn_parts parts;
    struct efs_put_ticket held = {.ino = 7}, other = {.ino = 8};
    memset(&t, 0x5a, sizeof(t)); memset(&parts, 0, sizeof(parts));
    reset(); f[7].published[0] = f[8].published[0] = 1; read_state = 0; read_rc = EFS_OK;
    FILE *g = fopen(gate, "w"); assert(g && !fclose(g) && !setenv("EFS_FAULT_PUB_APPLY_RACE_FILE", gate, 1));
    host_pub_unit_active = 1; host_pub_unit_ino = 7;
    assert(host_fault_pub_race_hold(&t, &parts, 3) == 1);
    assert(host_fault_pub_race_hold(&t, &parts, 3) == 0); /* one-shot: the file is gone */
    race_probe = 1;
    host_fault_pub_race_release(&h, &other); /* another file's pack passes and releases nothing */
    assert(!fins && !probes);
    host_fault_pub_race_release(&h, &held); /* the resend releases once and reads the ticket with the mutex free */
    assert(fins == 1 && probes == 1 && fin_coord == 3 && !memcmp(&fin_t, &t, sizeof(t)));
    host_fault_pub_race_release(&h, &held);
    assert(fins == 1 && probes == 1);
    race_probe = 0;
}
static int run(int verdict) { int hint = -1; return host_report_resolve(&h, recs, nr, irecs, ni, &me, verdict, &hint,0); }
int main(int argc, char **argv)
{
    uint32_t n = 9;
    assert(argc == 2);
    race(argv[1]);
    /* Proof from the current REPORT propagates only after all records apply;
     * a partially stale publication re-enters fresh authority checks. */
    reset(); file(2,1); rec(2,0,1); int hint=-1;
    assert(host_report_resolve(&h,recs,nr,irecs,ni,&me,EFS_OK,&hint,5)==EFS_OK && last_covered==5);
    assert(host_report_resolve(&h,recs,nr,irecs,ni,&me,EFS_ERR_STALE,&hint,5)==EFS_ERR_STALE && last_covered==0);

    /* K211: the apply lands between the ticket read and the mapping read: held. */
    reset(); assert(pack(0, EFS_PUT_TICKET_PUBLISHED, EFS_OK, &n) == EFS_OK && !n && inner.calls == 1);
    /* ... and the published ticket's floor passed meanwhile: a loser, not an error. */
    assert(pack(0, EFS_PUT_TICKET_RETIRED, EFS_OK, &n) == EFS_ERR_STALE && !n);
    /* Still ADMITTED (or gone) beside a mapping that names the object: refused as before. A failed read is itself. */
    assert(pack(0, 0, EFS_OK, &n) == EFS_ERR_PROTO && !n && held_reads == 2);
    assert(pack(0, 0, EFS_ERR_NOT_FOUND, &n) == EFS_ERR_PROTO);
    assert(pack(0, 0, EFS_ERR_IO, &n) == EFS_ERR_IO);
    /* A rejected ticket (K122 late image, a deleted file, the owner's settle) loses at the first read, nothing packed.
     * The second read (the mapping names the object) answers PROTO: no apply gets there, a rejected ticket published
     * nothing, and STALE would let the mount count the record committed. */
    reset(); first.state = EFS_PUT_TICKET_REJECTED;
    assert(pack(5, 0, EFS_OK, &n) == EFS_ERR_STALE && !n && !inner.calls && held_reads == 1);
    assert(pack(0, EFS_PUT_TICKET_REJECTED, EFS_OK, &n) == EFS_ERR_PROTO && !n && inner.calls == 1);
    /* A failed first read: another body under this identity (PROTO, test_put_ticket.c) is never "held". */
    first.rc = EFS_ERR_PROTO; assert(pack(5, 0, EFS_OK, &n) == EFS_ERR_PROTO && !n && !inner.calls);
    first.rc = EFS_ERR_NOT_FOUND; assert(pack(5, 0, EFS_OK, &n) == EFS_ERR_INVAL && !n && !inner.calls);
    /* A record to propose, and one already published, read the ticket once. */
    assert(pack(5, 0, EFS_OK, &n) == EFS_OK && n == 5 && held_reads == 1);
    reset(); f[1].published[0] = 1; assert(pack(5, 0, EFS_OK, &n) == EFS_OK && !n && !inner.calls);
    /* File 1 holds all it sent, file 2 lost one of two: 1 completes, 2 waits, the answer stays STALE. */
    reset(); file(1, 1); file(2, 1); rec(1, 0, 1); rec(2, 0, 1); rec(2, 1, 0);
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && f[1].done == 1 && !f[2].done);
    /* The loser's replay, alone, in a round some other file loses: its file completes now (catch-up takes every row
     * of the writer under the claim, the earlier one too). */
    reset(); file(2, 2); file(3, 1); rec(2, 1, 1); rec(3, 0, 0);
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && f[2].done == 1 && !f[3].done);
    /* Records of one file need not be adjacent; one unpublished anywhere in the request holds the file back. */
    reset(); file(1, 1); file(2, 1); rec(1, 0, 1); rec(2, 0, 1); rec(1, 1, 0);
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && !f[1].done && f[2].done == 1);
    /* No ticket (never admitted) is not held; a ticket that cannot be read answers BUSY. */
    reset(); file(1, 1); rec(1, 0, 1); f[1].ticket_rc[0] = EFS_ERR_NOT_FOUND;
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && !f[1].done);
    reset(); file(1, 1); rec(1, 0, 1); f[1].ticket_rc[0] = EFS_ERR_IO;
    assert(run(EFS_ERR_STALE) == EFS_ERR_BUSY && !f[1].done && !strcmp(host_report_note.phase, "append-complete"));
    /* No open append, a barrier left to retire: resolved without reading tickets. */
    reset(); file(1, 0); rec(1, 0, 0);
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && f[1].done == 1 && !held_reads);
    /* No cursor, or no barrier: nothing to do, no read of tickets. */
    reset(); file(1, 0); file(2, 0); f[1].watermark = 0; f[2].state_rc = EFS_ERR_NOT_FOUND; rec(1, 0, 1); rec(2, 0, 1);
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && !f[1].done && !f[2].done && !held_reads);
    reset(); file(1, 1); rec(1, 0, 1); f[1].state_rc = EFS_ERR_IO;
    assert(run(EFS_ERR_STALE) == EFS_ERR_BUSY && !f[1].done);
    /* A completion that fails: BUSY in a STALE round (the resend runs the pass again), itself in an OK round. */
    const int fails[] = {EFS_ERR_BUSY, EFS_ERR_IO, EFS_ERR_NOT_PRIMARY, EFS_ERR_FENCED};
    for (unsigned i = 0; i < 4; i++) {
        reset(); file(1, 1); rec(1, 0, 1); f[1].done_rc = fails[i];
        assert(run(EFS_ERR_STALE) == EFS_ERR_BUSY && !strcmp(host_report_note.phase, "append-complete"));
        reset(); file(1, 1); rec(1, 0, 1); f[1].done_rc = fails[i];
        assert(run(EFS_OK) == fails[i] && !strcmp(host_report_note.phase, "wait"));
    }
    /* The resend of that request: its records are published already, and the pass completes. */
    reset(); file(1, 1); rec(1, 0, 1);
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && f[1].done == 1);
    /* An OK round resolves every file without reading tickets, past the 32nd; a size alone resolves nothing. */
    reset();
    for (efs_ino_t i = 1; i <= 40; i++) { file(i, 1); rec(i, 0, 0); }
    file(41, 1);
    assert(run(EFS_OK) == EFS_OK && !held_reads && !f[41].done);
    for (efs_ino_t i = 1; i <= 40; i++) assert(f[i].done == 1);
    reset();
    for (efs_ino_t i = 1; i <= 40; i++) { file(i, 1); rec(i, 0, 1); }
    assert(run(EFS_ERR_STALE) == EFS_ERR_STALE && f[33].done == 1 && f[40].done == 1);
    /* An owed end counts only at the epoch it was granted at, and never lowers the size. */
    struct efs_ino_size_rec s = {.size = 100, .owed_end = 500, .owed_epoch = 7};
    assert(host_size_claim(&s, 7) == 500 && host_size_claim(&s, 8) == 100 && host_size_claim(&s, 6) == 100);
    s.owed_end = 50;
    assert(host_size_claim(&s, 7) == 100);
    puts("K194 report resolve: held files complete under STALE, failures answer BUSY, every file, owed end by epoch PASS");
    return 0;
}
'''
MUTANTS = {
    "reuse-on-stale": ("verdict==EFS_OK?covered:0", "covered"),
    'stale-ignores-held': ('if (held == 0)\n                    continue;', 'if (0)\n                    continue;'),
    'held-first-record-only': ('if (state != EFS_PUT_TICKET_PUBLISHED)\n            return 0;\n    }',
                               'return state == EFS_PUT_TICKET_PUBLISHED;\n    }'),
    'missing-ticket-held': ('if (rc == EFS_ERR_NOT_FOUND)\n            return 0;', 'if (rc == EFS_ERR_NOT_FOUND)\n            continue;'),
    'stale-keeps-failure': ('return EFS_ERR_BUSY;\n        }\n    }\n    return verdict;', 'return rc;\n        }\n    }\n    return verdict;'),
    'stale-hides-failure': ('return EFS_ERR_BUSY;\n        }\n    }\n    return verdict;', 'continue;\n        }\n    }\n    return verdict;'),
    'k165-rerun-phase': ('host_report_note.phase = "append-complete";', ';'),
    'barrier-needs-held': ('if (rc == EFS_OK && open) {', 'if (rc == EFS_OK) {'),
    'first-32-files': ('k < ino_count; k++) {\n        efs_ino_t', 'k < ino_count && k < 32; k++) {\n        efs_ino_t'),
    'size-alone-resolves': ('if (i == count)\n            continue;', 'if (0)\n            continue;'),
    'owed-any-epoch': ('s->owed_epoch == epoch && s->owed_end', 's->owed_end'),
    'k211-one-read': ('if (rc == EFS_OK && state == EFS_PUT_TICKET_PUBLISHED) return EFS_OK;\n        if', 'if'),
    'k211-any-state-held': ('if (rc == EFS_OK && state == EFS_PUT_TICKET_PUBLISHED) return EFS_OK;\n',
                            'if (rc == EFS_OK) return EFS_OK;\n'),
    'k211-settled-proto': ('if (rc == EFS_OK && state != EFS_PUT_TICKET_ADMITTED && state != EFS_PUT_TICKET_REJECTED) {\n            host_pub_stale_note',
                           'if (0) {\n            host_pub_stale_note'),
    'k211-read-error-proto': ('if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND) return rc;\n        /* A mapping',
                              '/* A mapping'),
    'k211-first-rejected': ('\n    if (state != EFS_PUT_TICKET_ADMITTED) {\n        host_pub_stale_note',
                            '\n    if (state != EFS_PUT_TICKET_ADMITTED && state != EFS_PUT_TICKET_REJECTED) {\n'
                            '        host_pub_stale_note'),
    'k211-second-rejected': ('if (rc == EFS_OK && state != EFS_PUT_TICKET_ADMITTED && state != EFS_PUT_TICKET_REJECTED) {',
                             'if (rc == EFS_OK && state != EFS_PUT_TICKET_ADMITTED) {'),
    'k211-first-read-error': ('    if (rc != EFS_OK) return rc;\n    if (state == EFS_PUT_TICKET_PUBLISHED) return EFS_OK;\n',
                              '    if (state == EFS_PUT_TICKET_PUBLISHED) return EFS_OK;\n'),
    'k211-race-any-file': (' || host_pub_race.ino != ticket->ino', ''),
    'k211-race-no-file': ('        host_pub_race.ino = host_pub_unit_ino;\n', ''),
    'k211-race-wait-locked': ('    pthread_mutex_unlock(&host_pub_race.mu);\n    host_fin_add(', '    host_fin_add('),
}
cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                                                '-I' + str(root / 'include')]
with tempfile.TemporaryDirectory(prefix='efs-k194-') as d:
    def build(name, text):
        c = Path(d) / (name + '.c')
        c.write_text(text)
        subprocess.run(cc + ([] if name == 'real' else ['-w']) + [str(c), '-o', str(Path(d) / name)], check=True)
        return subprocess.run([str(Path(d) / name), str(Path(d) / (name + '.gate'))], capture_output=True, text=True,
                              timeout=30)
    ok = build('real', code)
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K194: the production functions fail their cases'
    for name, (old, new) in MUTANTS.items():
        assert code.count(old) == 1, ('mutant pattern', name, code.count(old))
        assert build(name, code.replace(old, new)).returncode != 0, 'K194 mutant survived: ' + name
    print('K194 report resolve mutants (%d) killed PASS' % len(MUTANTS))
# The report loop runs the pass on a final verdict of OK or STALE only, and refuses an epoch that dates no end.
once = source[source.index('\nstatic void host_report_once(const struct efs_chunk_rec *recs'):]
once = once[:once.index('\n}\n')]
call = once.index('rc = host_report_resolve(h, recs, count, irecs, ino_count, session, rc, &hint,report_covered);')
assert 'if (!no_resolve && (rc == EFS_OK || rc == EFS_ERR_STALE))' in once[call - 160:call], 'resolve gate'
assert once.index('host_report_stale_verdict(') < call, 'the pass must see the final verdict'
assert re.search(r'if \(!irecs\[i\]\.owed_end && irecs\[i\]\.owed_epoch\)', once), 'malformed owed epoch must be refused'
print('K194 report loop: resolve on a final OK or STALE verdict, owed epoch without an end refused PASS')

# No proof cache: the mask starts empty per RPC and records only successful reads.
assert 'uint8_t report_covered=0;' in once
assert 'if(rc==EFS_OK)report_covered|=(uint8_t)(1u<<need[i]);' in once
assert once.index('rc = host_read_index(h, need[i], &hint);') < once.index('if(rc==EFS_OK)report_covered|=') < call
assert once.index('host_pub_batch_wait(') < call
