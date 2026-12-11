#!/usr/bin/env python3
"""K328 follow-up: rv_watch_pass (sliced from src/server/recovery.c) on a retired degraded mark whose
local copy is not proven, and on a mark check that fails. The expected results are a proposal: keep
watching on an I/O error; mark again through rv_mark() when the local copy is gone. Red on devel 57d07534a. Run: python3 scripts/evidence/k328/watch_pass.py"""
import os, shlex, shutil, subprocess, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
s = Path(os.environ.get('RECOVERY_SOURCE', root/'src/server/recovery.c')).read_text()
def cut(start, end):
    a = s.index(start)
    return s[a:s.index(end, a)]
code = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <efs/common.h>
#include <efs/meta_apply.h>
#include <efs/protocol.h>
#define RV_EXPORT 1u
struct efsd_server;
struct server_recovery_files { uint64_t checked, dropped, bytes_dropped, foreign; };
static struct {
    pthread_mutex_t mu;
    struct efsd_server *s;
    struct efs_meta_degraded *marks;
    uint32_t nmarks;
    struct { uint64_t rebuilt, superseded, rebuild_waiting; } st;
} rv = {.mu = PTHREAD_MUTEX_INITIALIZER};
/* What the store answers for the local copy, and what the metadata leader
 * answers to a new mark: OK while the object is live, NOT_FOUND once gone. */
static int check_rc, local_rc, metadata_rc, marks_asked;
static int rv_stopping(void) { return 0; }
void server_degraded_mark_encode(uint8_t *q, const struct efs_meta_degraded *d) { (void)q; (void)d; }
static int server_raft_host_degraded_check(const uint8_t *m) { (void)m; return check_rc; } /* NOT_FOUND: retired */
static int server_recovery_fragment_check(struct efsd_server *s, efs_export_id_t e, efs_ino_t i, uint32_t ci,
        uint32_t fi, uint64_t g, const uint8_t *x, struct server_recovery_files *c)
{ (void)s; (void)e; (void)i; (void)ci; (void)fi; (void)g; (void)x; (void)c; return local_rc; }
static __attribute__((unused)) int rv_mark(const struct efs_meta_degraded *d, int v)
{ (void)d; (void)v; marks_asked++; if (metadata_rc == EFS_ERR_NOT_FOUND) rv.st.superseded++; return 0; }
''' + cut('#define RV_ADD', '\n\n') + '\n' + cut('static int rv_transient(int rc)', '\nstatic int rv_fail') \
    + cut('static void rv_watch_pass(void)', '\n/* One pass over the segment marks') + r'''
static int run(const char *name, int check, int local, int metadata)
{
    static struct efs_meta_degraded one;
    memset(&one, 0, sizeof(one));
    one.missing_mask = 1;
    rv.marks = &one; rv.nmarks = 1;
    memset(&rv.st, 0, sizeof(rv.st));
    check_rc = check; local_rc = local; metadata_rc = metadata; marks_asked = 0;
    rv_watch_pass();
    printf("%s: superseded=%llu still_watched=%u asked_metadata=%d", name,
           (unsigned long long)rv.st.superseded, rv.nmarks, marks_asked);
    return 0;
}
int main(void)
{
    int bad = 0, ok;
    run("retired mark, local read fails (EIO), object live", EFS_ERR_NOT_FOUND, EFS_ERR_IO, EFS_OK);
    ok = !rv.st.superseded && rv.nmarks == 1;
    puts(ok ? " PASS" : " FAIL"); bad |= !ok;
    run("retired mark, local copy absent or just dropped, object live", EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND, EFS_OK);
    ok = !rv.st.superseded && marks_asked == 1;
    puts(ok ? " PASS" : " FAIL"); bad |= !ok;
    run("retired mark, local copy absent, object gone (control)", EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND);
    ok = rv.st.superseded == 1 && !rv.nmarks;
    puts(ok ? " PASS" : " FAIL"); bad |= !ok;
    run("mark check itself fails (EIO), mark still there", EFS_ERR_IO, EFS_ERR_NOT_FOUND, EFS_OK);
    ok = !rv.st.superseded && rv.nmarks == 1;
    puts(ok ? " PASS" : " FAIL"); bad |= !ok;
    return bad;
}
'''
d = Path(tempfile.mkdtemp(prefix='efs-k328-watch-'))
try:
    (d/'test.c').write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE', '-O1', '-g',
                   '-I' + str(root/'include'), str(d/'test.c'), '-lpthread', '-o', str(d/'test')], check=True)
    raise SystemExit(subprocess.run([str(d/'test')], timeout=30).returncode)
finally:
    shutil.rmtree(d)
