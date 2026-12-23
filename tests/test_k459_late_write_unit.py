#!/usr/bin/env python3
"""K459: a write() that passed the latch check and then waited behind the REPORT that gave up. Each production caller
of write_accept_begin must answer an error and install nothing. RED until the latch is read again inside the slot.
The latch is the production registry: with no give-up standing anywhere, reading it takes no lock."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/write.c').read_text()


def function(name):
    m = re.search(r'^(?:static )?int ' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2]


registry = s[s.index('#define WB_ERROR_BUCKETS'):s.index('static void dcache_cycle_sent(struct efs_chunk_rec *r, uint64_t seq);')]
registry = registry.replace(re.search(r'^static uint32_t data_chunk_size\(void\)\n\{.*?\n\}', registry, re.M | re.S).group(0), '')

code = r'''
#include <errno.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <pthread.h>
#include "client_internal.h"
struct efs_client g_client;
#include "efs/wb_recovery.h"
static int gives_up, ran, locks;
uint64_t efs_client_lost_byte(efs_ino_t i) { (void)i; return UINT64_MAX; }
static int counted_lock(pthread_mutex_t *m);
#define pthread_mutex_lock(m) counted_lock(m)
''' + registry + r'''
#undef pthread_mutex_lock
static int counted_lock(pthread_mutex_t *m) { if (m == &g_wb_error_mu) locks++; return pthread_mutex_lock(m); }
/* The wait for the slot: the REPORT that held it gave a write up. */
static uint64_t pub_wait_end_ms(void) { return 0; }
static int pub_get_locked(efs_ino_t i, int report, uint64_t end) { (void)i; (void)report; (void)end; if (gives_up) (void)wb_error_record_add(i); return 0; }
static void write_accept_end(int slot) { (void)slot; }
static int dcache_try_patch_run(efs_ino_t i, uint64_t o, uint32_t n, const uint8_t *p) { (void)i; (void)o; (void)n; (void)p; ran++; return 0; }
static int dcache_store_full_owned_run(efs_ino_t i, uint32_t c, uint8_t *p, uint32_t n) { (void)i; (void)c; (void)p; (void)n; ran++; return 0; }
static int client_write_run(efs_ino_t i, uint64_t o, size_t n, const char *p) { (void)i; (void)o; (void)n; (void)p; ran++; return 0; }
static int write_chunks_no_replicate(efs_ino_t i, uint64_t o, size_t n, const char *p) { (void)i; (void)o; (void)n; (void)p; ran++; return 0; }
static uint32_t data_chunk_size(void) { return 131072; }
int efs_client_report_admit(uint64_t n) { (void)n; return EFS_OK; }
void efs_client_report_unreserve(void) {}
void efs_client_mtime_unpin(efs_ino_t i) { (void)i; }
void efs_client_lock_dir(efs_ino_t i) { (void)i; }
void efs_client_unlock_dir(efs_ino_t i) { (void)i; }
int efs_export_get_inode(struct efs_export *x, efs_ino_t i, struct efs_inode *o) { (void)x; (void)i; memset(o, 0, sizeof(*o)); return 0; }
#undef EFS_METRIC_SCOPE
#define EFS_METRIC_SCOPE(x) ((void)0)
''' + '\n'.join(function(n) for n in ('write_accept_begin', 'efs_dcache_try_patch', 'efs_dcache_store_full_owned', 'efs_client_write',
                                      'efs_client_write_no_replicate')) + r'''
int main(void)
{
    uint8_t p[16] = {1};
    int bad = 0;
    const char *name[] = { "try_patch", "store_full_owned", "client_write", "write_no_replicate" };
    for (gives_up = 0; gives_up < 2; gives_up++)
        for (int k = 0; k < 4; k++) {
            ran = 0;
            int rc = k == 0 ? efs_dcache_try_patch(7, 0, 16, p)
                   : k == 1 ? efs_dcache_store_full_owned(7, 0, p, 131072)
                   : k == 2 ? efs_client_write(7, 0, 16, (char *)p)
                   : efs_client_write_no_replicate(7, 0, 16, (char *)p);
            int eio = k < 2 ? -EIO : EFS_ERR_IO;
            if (gives_up ? (rc != eio || ran) : (rc != 0 || ran != 1)) {
                printf("%s%s: rc=%d installed=%d\n", name[k], gives_up ? " after a give-up in the wait" : " (control)", rc, ran);
                bad++;
            }
            if (gives_up) wb_error_record_resolve(7);
        }
    /* Every way a give-up ends leaves the latch read lock-free again; a standing one still answers, for its file only. */
    const char *end[] = { "resolve", "discard", "truncate", "report ended the byte" };
    for (int k = 0; k < 4; k++) {
        uint64_t at = wb_error_record_add(9);
        (void)wb_error_record_add(11);
        if (k >= 2) wb_error_given_up(9); /* no lost byte stands: it settles here */
        if (k == 0) wb_error_record_resolve(9);
        if (k == 1) wb_error_record_discarded(9, at);
        if (k == 2) efs_wb_loss_cleared(9);
        if (k == 3) wb_loss_ended(9);
        if (efs_wb_inode_stalled(9) || !efs_wb_inode_stalled(11)) { printf("%s: 9=%d 11=%d\n", end[k], efs_wb_inode_stalled(9), efs_wb_inode_stalled(11)); bad++; }
        wb_error_record_resolve(11);
        locks = 0;
        if (efs_wb_inode_stalled(9) || efs_wb_inode_stalled(11) || locks) { printf("%s: locks=%d with no give-up standing\n", end[k], locks); bad++; }
    }
    if (!bad)
        puts("K459 late write: PASS");
    return bad != 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k459-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-w', '-I' + str(root / 'include'),
                                                    '-I' + str(root / 'src/client'), str(p), '-o', str(p.with_suffix(''))]
    subprocess.run(cc, check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=15)
