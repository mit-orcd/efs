#!/usr/bin/env python3
"""K330: rv_watch_pass, with the real rv_mark (both sliced from src/server/recovery.c), on a watched
degraded mark whose rebuilt copy is not proven. Store and metadata answers are stubbed.
Run: python3 scripts/evidence/k328/watch_pass.py   (RECOVERY_SOURCE=<file> for another recovery.c)"""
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
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <efs/common.h>
#include <efs/meta_apply.h>
#include <efs/protocol.h>
#define RV_EXPORT 1u
#define RV_RETRY_MS 1u
struct efsd_server;
struct server_recovery_files { uint64_t checked, dropped, bytes_dropped, foreign; };
static struct {
    pthread_mutex_t mu;
    struct efsd_server *s;
    struct efs_meta_degraded *marks;
    uint32_t nmarks, capmarks;
    uint64_t forward_logged_ms;
    struct { uint64_t rebuilt, superseded, rebuild_waiting, marked, already_marked, unrecoverable, forward_failures; } st;
} rv = {.mu = PTHREAD_MUTEX_INITIALIZER};
/* check_rc: is the watched mark there (NOT_FOUND: retired). local_rc: the
 * store's proof of the copy. mark_rc: the leader's answer to a new mark (OK
 * written, NOT_FOUND the object is gone). */
static int check_rc, local_rc, mark_rc, marks_asked;
static int rv_stopping(void) { return 0; }
static int rv_wait(unsigned ms) { (void)ms; return 1; }
static int rv_fail(const char *fmt, ...) { (void)fmt; return -1; }
#define rv_reason(...) ((void)0)
#define efs_telemetry_log(...) ((void)0)
#define server_fault_crash_point(x) ((void)0)
#define efs_strerror(x) "error"
#define server_degraded_mark_encode(q, d) ((void)(q), (void)(d))
static int server_raft_host_degraded_check(const uint8_t *m) { (void)m; return check_rc; }
static int server_raft_host_recovery_mark(const struct efs_meta_degraded *d) { (void)d; marks_asked++; return mark_rc; }
static int server_put_sync_void_all(const char *why) { (void)why; abort(); } /* the watch pass voids nothing */
static int server_recovery_fragment_check(struct efsd_server *s, efs_export_id_t e, efs_ino_t i, uint32_t ci,
        uint32_t fi, uint64_t g, const uint8_t *x, struct server_recovery_files *c)
{ (void)s; (void)e; (void)i; (void)ci; (void)fi; (void)g; (void)x; (void)c; return local_rc; }
''' + cut('#define RV_ADD', '\n\n') + '\n' + cut('#define RV_FORWARD_LOG_MS', '\n') + '\n' \
    + cut('static uint64_t rv_now_ms(void)', '\n}\n') + '\n}\n' + cut('static int rv_transient(int rc)', '\nstatic int rv_fail') \
    + cut('static int rv_grow(', '\n}\n') + '\n}\n' \
    + cut('static int rv_note_mark(', '\n/* Is this store\'s fragment') \
    + cut('static void rv_watch_pass(void)', '\n/* One pass over the segment marks') + r'''
static int bad;
static void cell(const char *name, int check, int local, int mark,
                 unsigned watched, int asked, unsigned superseded, unsigned marked) /* asked -1: either */
{
    free(rv.marks);
    rv.marks = calloc(1, sizeof(*rv.marks));
    rv.marks[0].missing_mask = 1;
    rv.nmarks = rv.capmarks = 1;
    memset(&rv.st, 0, sizeof(rv.st));
    check_rc = check; local_rc = local; mark_rc = mark; marks_asked = 0;
    rv_watch_pass();
    int ok = rv.nmarks == watched && (asked < 0 || marks_asked == asked) &&
             rv.st.superseded == superseded && rv.st.marked == marked && !rv.st.rebuilt;
    printf("%s: watched=%u marks_asked=%d superseded=%llu marked=%llu %s\n", name, rv.nmarks, marks_asked,
           (unsigned long long)rv.st.superseded, (unsigned long long)rv.st.marked, ok ? "PASS" : "FAIL");
    bad |= !ok;
}
int main(void)
{
    cell("retired, copy unreadable (EIO), object live", EFS_ERR_NOT_FOUND, EFS_ERR_IO, EFS_OK, 1, 0, 0, 0);
    cell("retired, copy gone, object live: marked again", EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND, EFS_OK, 1, 1, 0, 1);
    cell("retired, copy gone, object gone (control)", EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND, 0, -1, 1, 0);
    cell("mark check fails (EIO): nothing decided", EFS_ERR_IO, EFS_ERR_NOT_FOUND, EFS_OK, 1, 0, 0, 0);
    cell("re-mark fails (PROTO): one try, kept", EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND, EFS_ERR_PROTO, 1, 1, 0, 0);
    cell("re-mark busy, daemon stopping: returns, kept", EFS_ERR_NOT_FOUND, EFS_ERR_NOT_FOUND, EFS_ERR_BUSY, 1, 1, 0, 0);
    free(rv.marks);
    return bad;
}
'''
d = Path(tempfile.mkdtemp(prefix='efs-k330-watch-'))
try:
    (d/'test.c').write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE', '-O1', '-g',
                   '-I' + str(root/'include'), str(d/'test.c'), '-lpthread', '-o', str(d/'test')], check=True)
    raise SystemExit(subprocess.run([str(d/'test')], timeout=30).returncode)
finally:
    shutil.rmtree(d)
