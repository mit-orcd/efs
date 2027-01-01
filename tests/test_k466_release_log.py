#!/usr/bin/env python3
"""K466: distinguish drain, hand-back and RELEASE errors, with silent success."""
from pathlib import Path
import subprocess
import tempfile

from delegation_refused_read import refused_read_source
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
code = refused_read_source(root).split('static void *reader(void *unused)')[0]
# Only modify the fixture's fake lock, identity and member reply.
for old, new in (
    ('static int identity(struct efs_opid *id) {',
     'static int fault;\nstatic int identity(struct efs_opid *id) { if (fault == 1) return EFS_ERR_IO;'),
    ('return pthread_mutex_lock(m) ?', 'if (fault == 2) return EFS_ERR_BUSY; return pthread_mutex_lock(m) ?'),
    ('if (op == EFS_DELEG_SURRENDER) {',
     'if (op == EFS_DELEG_SURRENDER) { if (fault == 4) return EFS_ERR_ACCES;'),
):
    assert code.count(old) == 1
    code = code.replace(old, new)
code += r"""
int main(void)
{
    file = (struct efs_file_delegation){.ino=4097, .gen=3, .grant=81, .references=1, .exclusive=1};
    assert(!pthread_mutex_init(&file.transition, NULL));
    efs_cv_init(&file.changed);
    fault = 1;
    assert(reconcile(&file, 0, CLOSE_DESCRIPTION) == EFS_ERR_IO);
    fault = 2;
    assert(reconcile(&file, 0, CLOSE_DESCRIPTION) == EFS_ERR_NO_QUORUM);
    fault = 3;
    assert(reconcile(&file, 0, CLOSE_DESCRIPTION) == EFS_ERR_QUOTA && flushes == 1 && !surrendered);
    flushes = REFUSALS;
    fault = 4;
    assert(reconcile(&file, 0, CLOSE_DESCRIPTION) == EFS_ERR_ACCES && !surrendered);
    fault = 0;
    assert(reconcile(&file, 0, CLOSE_DESCRIPTION) == EFS_OK && surrendered);
    return 0;
}
"""

release = (root / 'src/client/efs_fuse/release.c').read_text()
a = release.index('int efs_fuse_release_ino(')
release = r"""
#include <efs/common.h>
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t lock_owner; int flock_release; };
struct efs_file_handle { uint64_t flock_owner; int flock_owner_known; };
static struct { uint64_t flock_token; } g_client;
static int detach, lock, closes;
static pthread_mutex_t edge_mu = PTHREAD_MUTEX_INITIALIZER;
static efs_ino_t efs_file_ino(struct fuse_file_info *fi, efs_ino_t ino) { return ino; }
static int virt_kind(efs_ino_t ino) { return 0; }
static void efs_file_close(struct fuse_file_info *fi) { closes++; }
static void efs_open_give_back_try(efs_ino_t ino) {}
static void efs_open_give_back_done(void) {}
static void efs_client_note_meta_change(int force) {}
static void efs_fuse_plock_release_desc(efs_ino_t i, struct fuse_file_info *fi) {}
static int efs_delegation_detach(struct fuse_file_info *fi) { return detach; }
static pthread_mutex_t *open_edge_mu(efs_ino_t i) { return &edge_mu; }
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi) { return NULL; }
static int efs_open_flock_release_locked(efs_ino_t i, uint64_t o) { return lock; }
static void efs_fuse_log_err(const char *s, int r, efs_ino_t i, int o, int n, const char *p) {}
static int efs_close_note(efs_ino_t i, int *leased) { return 0; }
#define CLOSE_ADMIT_SPINS 1
static int efs_open_release_pending(efs_ino_t i) { return 0; }
static int efs_client_rpc_past_deadline(void) { return 0; }
static int efs_open_close_unadmitted(efs_ino_t i) { return 0; }
static void efs_client_opid_wait(int n) {}
static void efs_client_stage_evict_ino(efs_ino_t i) {}
static int efs_rc_to_errno(int rc) { return rc ? -EIO : 0; }
""" + release[a:release.index('\n}', a) + 2] + r"""
int main(void)
{
    struct fuse_file_info fi = {.flock_release=1};
    detach = EFS_ERR_NO_QUORUM;
    assert(efs_fuse_release_ino(4097, &fi) == -EIO);
    detach = 0; lock = EFS_ERR_IO;
    assert(efs_fuse_release_ino(4097, &fi) == -EIO);
    lock = 0;
    assert(!efs_fuse_release_ino(4097, &fi) && closes == 3);
    return 0;
}
"""

with tempfile.TemporaryDirectory(prefix="efs-k466-") as tmp:
    got = []
    for name, src in [('recall', code), ('release', release)]:
        path = Path(tmp) / name
        path.with_suffix('.c').write_text(src)
        extra = [str(root / 'src/client/progress.c')] if name == 'recall' else []
        subprocess.run(['cc', '-std=gnu11', '-pthread', '-Wall', '-Werror', '-Wno-unused-variable',
                        '-Wno-unused-function', *cflags(), f'-I{root}/include', f'-I{root}/src/client',
                        str(path.with_suffix('.c')), *extra, '-o', str(path)], check=True)
        run = subprocess.run(wrap() + [str(path)], timeout=timeout(20), text=True,
                             stderr=subprocess.PIPE)
        assert run.returncode == 0, run.stderr
        got.extend(line for line in run.stderr.splitlines() if line.startswith('delegation-error '))
expected = [
    'identity rc=-1', 'transition rc=-8', 'flush rc=-11', 'observe rc=-11',
    'surrender rc=-16', 'observe rc=-16', 'release-detach rc=-8', 'release-flock rc=-1',
]
assert got == ['delegation-error ino=4097 step=' + item for item in expected], (got, expected)
print("PASS K466: eight ordered error records, inode and result intact, silent success")
