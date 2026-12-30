#!/usr/bin/env python3
"""Listing a large directory: work grows with the entries, and the first entry needs one metadata request.

The real ll_readdir() (ll_run.c) over the real per-handle listing (getattr.c) and a fake metadata server
that continues from the last name returned. Loop iterations of ll_readdir() are counted by the harness.
"""
from pathlib import Path
import re, subprocess, tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
get = (root / 'src/client/efs_fuse/getattr.c').read_text()
hdr = (root / 'src/client/efs_fuse/getattr.h').read_text()
run = (root / 'src/client/efs_fuse/ll_run.c').read_text()

structs = hdr[hdr.index('struct readdir_ent {'):hdr.index('uint64_t fuse_now_us(void);')]
listing = get[get.index('struct efs_dirh *dirh_new('):get.index('int efs_fuse_access_ino(')]
reply = run[run.index('void ll_readdir('):run.index('void ll_releasedir(')]
reply, loops = re.subn(r'\bfor \(([^;]*);', r'for (\1; steps++,', reply)

code = r'''
#include "efs/busy_pace.h"
#include "efs/metadata.h"
#include "efs/protocol.h"
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
typedef uint64_t fuse_ino_t;
typedef void *fuse_req_t;
struct fuse_file_info { uint64_t fh; };
struct fuse_ctx { uid_t uid; gid_t gid; };
#define FUSE_ROOT_ID 1
#define LL_REPLACED(req, ino) do { } while (0)
#define LL_REQUEST(q) do { } while (0)
static fuse_req_t t_req; static uint64_t ll_t0; static uint64_t stats_now_ms(void) { return 0; }
static struct { efs_export_id_t export_id; } g_client = {1};
static struct fuse_ctx context = {0, 0};
static unsigned long long steps;
static int virt_kind(fuse_ino_t ino) { (void)ino; return 0; }
static int commands_enabled(void) { return 0; }
static fuse_ino_t virt_parent(fuse_ino_t ino) { return ino; }
static fuse_ino_t virt_commands_ino(fuse_ino_t ino) { return ino; }
static int virtual_access(efs_ino_t ino) { (void)ino; return 0; }
static const struct fuse_ctx *ll_ctx(void) { return &context; }
static int check_access(const struct efs_inode *p, uid_t u, gid_t g, int m) { (void)p; (void)u; (void)g; (void)m; return 0; }
static int fuse_stat_errno(int rc) { return rc == EFS_ERR_NOT_FOUND ? -ENOENT : -EIO; }
static int refreshes, stats;
static int efs_client_stat_refresh(efs_ino_t ino, struct efs_inode *p) { refreshes++; *p = (struct efs_inode){.ino = ino, .mode = S_IFDIR | 0755}; return 0; }
static int efs_client_stat_ino(efs_ino_t ino, struct efs_inode *p) { stats++; *p = (struct efs_inode){.ino = ino, .mode = S_IFDIR | 0755}; return 0; }

/* No request here, so dirh_page() asks once; its retry is test_k465_long_listing. */
static uint64_t efs_request_end_ms(void) { return 0; }
static uint64_t efs_wait_now_ms(void) { return 0; }
static void efs_request_end_renew(void) { }
static void efs_client_rpc_set_deadline_ms(uint64_t ms) { (void)ms; }
static int efs_client_rpc_past_deadline(void) { return 0; }

/* Server: names n0000000 .. in order; a request continues strictly after after_name. */
#define SLOTS 210000
static unsigned char present[SLOTS];
static unsigned top, requests, fail_at, empty_pages, again_at; static int fail_rc;
static int efs_client_rpc_readdir_cur(efs_export_id_t x, efs_ino_t parent, struct efs_inode *ents,
                                      uint32_t *n, uint32_t *src, char *name, uint32_t *done)
{
    (void)x; (void)parent;
    unsigned i = name[0] ? (unsigned)atoi(name + 1) + 1 : 0, got = 0;
    if (++requests == fail_at) return fail_rc;
    if (empty_pages) { empty_pages--; *n = 0; *done = 0; return 0; }
    /* A directory split can return an earlier name again. */
    if (requests == again_at) { memset(&ents[got], 0, sizeof(ents[got])); strcpy(ents[got].name, "n0000000"); ents[got].ino = 1000; ents[got++].mode = S_IFREG; }
    for (; i < top && got < *n; i++) {
        if (!present[i]) continue;
        memset(&ents[got], 0, sizeof(ents[got]));
        snprintf(ents[got].name, EFS_MAX_NAME, "n%07u", i);
        ents[got].ino = 1000 + i;
        ents[got++].mode = S_IFREG;
        snprintf(name, EFS_MAX_NAME, "n%07u", i);
    }
    while (i < top && !present[i]) i++;
    *n = got; *src = 0; *done = i >= top;
    return 0;
}

static char replybuf[65536];
static char *reply_buffer_get(int which, size_t size) { (void)which; assert(size <= sizeof(replybuf)); return replybuf; }
static unsigned seen[SLOTS], emitted, dots, first_at, in_reply;
static off_t last_off, off_of[SLOTS]; static int error, replies; static size_t reply_used;
static int dirbuf_add(fuse_req_t req, char *buf, size_t size, size_t *used, const char *name,
                      fuse_ino_t ino, mode_t mode, off_t cookie)
{
    (void)req; (void)buf; (void)ino; (void)mode;
    size_t need = (24 + strlen(name) + 7) / 8 * 8;
    if (*used + need > size) return 1;
    *used += need; assert(cookie > last_off); last_off = cookie; in_reply++;
    if (name[0] == '.') { dots++; return 0; }
    unsigned i = (unsigned)atoi(name + 1);
    if (!first_at) first_at = requests;
    seen[i]++; off_of[i] = cookie; emitted++;
    return 0;
}
static int fuse_reply_buf(fuse_req_t req, const char *b, size_t n) { (void)req; (void)b; assert(!t_req); reply_used = n; replies++; return 0; }
static int fuse_reply_err(fuse_req_t req, int e) { (void)req; assert(!t_req); error = e; return 0; }
struct readdir_collect_arg;
static int efs_fuse_readdir_ino(fuse_ino_t ino, struct readdir_collect_arg *col, struct efs_inode *self_out);
''' + structs + listing + reply + r'''
static struct fuse_file_info fi;
static void fill(unsigned n)
{
    memset(present, 0, sizeof(present)); top = n;
    for (unsigned i = 0; i < n; i++) present[i] = 1;
}
static void opened(void)
{
    memset(seen, 0, sizeof(seen));
    steps = 0; requests = fail_at = empty_pages = again_at = emitted = dots = first_at = 0; error = 0; replies = refreshes = stats = 0;
    fi.fh = (uint64_t)(uintptr_t)dirh_new(42);
}
static void closed(void) { dirh_free((struct efs_dirh *)(uintptr_t)fi.fh); }
/* One getdents: returns the entries of one reply, 0 at end of directory, -errno. */
static int step(off_t off)
{
    last_off = off; in_reply = 0; error = 0; reply_used = 0;
    ll_readdir((void *)1, 42, 4096, off, &fi);
    return error ? -error : (int)in_reply;
}
static off_t drain(off_t off) { int rc; while ((rc = step(off)) > 0) off = last_off; assert(!rc); return off; }
static void once(unsigned n) { for (unsigned i = 0; i < n; i++) if (present[i]) assert(seen[i] == 1); }

int main(void)
{
    int bad = 0;
    unsigned sizes[] = {1000, 10000, 100000};
    for (unsigned k = 0; k < 3; k++) {
        unsigned n = sizes[k], pages = (n + EFS_READDIR_MAX - 1) / EFS_READDIR_MAX;
        fill(n); opened(); drain(0); once(n);
        assert(emitted == n && dots == 2);
        printf("%u names: %llu list steps, %u requests before the first entry, %u requests in all, %d replies\n",
               n, steps, first_at, requests, replies);
        bad |= steps > n + 2ull * replies || first_at != 1 || requests != pages;
        closed();
    }
    fflush(stdout);
    assert(!bad);

    /* Small directory: one listing request and one permission refresh, as before. */
    fill(200); opened(); drain(0); once(200); assert(requests == 1 && refreshes == 1); closed();
    fill(0); opened(); drain(0); assert(requests == 1 && dots == 2 && !emitted); closed();

    /* seekdir(): back to an earlier place, and forward past what a new handle holds. */
    fill(10000); opened(); drain(0);
    memset(seen, 0, sizeof(seen)); drain(off_of[4999]); assert(!seen[4999] && seen[5000] == 1 && seen[9999] == 1); closed();
    opened(); drain(2 + 7000); assert(!seen[6999] && seen[7000] == 1 && seen[9999] == 1); closed();
    opened(); assert(step(2 + 20000) == 0 && !error); closed();

    /* A page that gives no name is not end of directory. */
    fill(10); opened(); empty_pages = 3; assert(step(2) == 10 && requests == 4); closed();

    /* A failed page: the error reaches the caller, and the next call continues where it stood. */
    fill(1000); opened(); fail_at = 1; fail_rc = EFS_ERR_IO;
    assert(step(0) == -EIO);
    assert(step(0) > 0); closed();
    opened(); fail_at = 3; fail_rc = EFS_ERR_IO;
    off_t off = 0; int rc; while ((rc = step(off)) > 0) off = last_off;
    assert(rc == -EIO && emitted == 2 * EFS_READDIR_MAX);
    drain(off); once(1000); assert(emitted == 1000); closed();

    /* A name returned again by a later page (directory split) is returned once. */
    fill(1000); opened(); again_at = 3; drain(0); once(1000); assert(emitted == 1000); closed();

    /* Names removed and added while the listing is read: the others exactly once. */
    fill(5000); opened();
    off = 0; while (emitted < 600) { assert(step(off) > 0); off = last_off; }
    for (unsigned i = 0; i < 5000; i += 3) present[i] = 0;
    for (unsigned i = 5000; i < 6000; i++) present[i] = 1;
    top = 6000;
    drain(off);
    for (unsigned i = 0; i < 6000; i++) assert(seen[i] <= 1);
    for (unsigned i = 0; i < 5000; i++) if (i % 3) assert(seen[i] == 1);
    closed();

    /* Created, removed and renamed between pages, and each time the very name the next page continues
     * after is removed: a name that exists during the whole listing appears exactly once. */
    {
        static unsigned char touched[SLOTS];
        unsigned cursors = 0;
        fill(6000);
        for (unsigned i = 1; i < 6000; i += 2) present[i] = 0;
        opened();
        struct efs_dirh *dh = (struct efs_dirh *)(uintptr_t)fi.fh;
        off = 0;
        for (unsigned round = 0; step(off) > 0; round++) {
            off = last_off;
            if (dh->done) continue;
            unsigned cur = (unsigned)atoi(dh->next_name + 1);
            if (present[cur]) { present[cur] = 0; touched[cur] = 1; cursors++; }
            unsigned e = (round * 613 % 3000) * 2, o = (round * 397 % 3000) * 2 + 1;
            present[e] = 0; touched[e] = 1;          /* removed, or renamed from */
            present[o] = 1; touched[o] = 1;          /* created, or renamed to */
        }
        assert(cursors >= 5 && !error);
        for (unsigned i = 0; i < 6000; i++) assert(seen[i] <= 1);
        for (unsigned i = 0; i < 6000; i += 2) if (!touched[i]) assert(seen[i] == 1);
        closed();
    }


    /* rewinddir() (K522): offset 0 shows the directory as it is now, after a whole or a part listing. */
    for (unsigned part = 0; part < 2; part++) {
        fill(600); opened();
        if (part) assert(step(0) > 0); else drain(0);
        for (unsigned i = 0; i < 600; i += 2) present[i] = 0;
        present[600] = 1; top = 601;
        memset(seen, 0, sizeof(seen)); drain(0);
        for (unsigned i = 0; i < 601; i++) assert(seen[i] == present[i]);
        assert(refreshes == 1); /* permission stays as checked for this handle */
        closed();
    }

    puts("large listing: counts grow with the entries, seekdir, rewinddir, failed and empty pages, repeats and churn PASS");
    return 0;
}
'''
assert loops >= 1 or 'for (' not in reply

with tempfile.TemporaryDirectory(prefix='efs-readdir-large-') as d:
    c, exe = Path(d) / 't.c', Path(d) / 't'
    c.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function'] + cflags()
                   + ['-I' + str(root / 'include'), str(c), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=60)
