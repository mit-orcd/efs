#!/usr/bin/env python3
# K388 EXPERIMENT, scratch tree only, not for landing: the end of a write() call found by an fsync() probe.
# The member's per-file turn is stood in by flock() on K388_TURN/turn.<ino>, shared by the mounts of one host:
# a mount takes it before the first request of a write() and gives it up while serving the FSYNC that a helper
# thread sends on the file through the same mount. The kernel sends that FSYNC only between write() calls.
# Apply after trace.py/hold.py (this block then runs before the hold). Unset K388_TURN: no change.
def patch(path, anchor, new, before=False, count=1):
    t = open(path).read()
    assert t.count(anchor) >= 1, anchor
    t = t.replace(anchor, new + anchor if before else anchor + new, count)
    open(path, 'w').write(t)


w = 'src/client/efs_fuse/write.c'
code = r'''
#include <dirent.h>
#include <fcntl.h>
#include <spawn.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <sys/syscall.h>
extern const char *k388_mnt(void);
static pthread_mutex_t k388_mu = PTHREAD_MUTEX_INITIALIZER;
static struct { efs_ino_t ino; int fd, held; } k388_t[4096];
static pid_t k388_tids[256];

int k388_is_probe(pid_t tid)
{
    int yes = 0;
    pthread_mutex_lock(&k388_mu);
    for (int i = 0; i < 256; i++)
        yes |= tid && k388_tids[i] == tid;
    pthread_mutex_unlock(&k388_mu);
    return yes;
}

static void k388_tid(pid_t from, pid_t to)
{
    pthread_mutex_lock(&k388_mu);
    for (int i = 0; i < 256; i++)
        if (k388_tids[i] == from) {
            k388_tids[i] = to;
            break;
        }
    pthread_mutex_unlock(&k388_mu);
}

/* One line per probe event in K388_TURN/probes.log: it outlives a test that removes its mount logs. */
void k388_note(const char *what, efs_ino_t ino)
{
    char p[512];
    const char *dir = getenv("K388_TURN");
    snprintf(p, sizeof(p), "%s/probes.log", dir ? dir : "/nonexistent");
    FILE *f = fopen(p, "a");
    if (f) {
        fprintf(f, "%s %llu\n", what, (unsigned long long)ino);
        fclose(f);
    }
}

void k388_release(efs_ino_t ino)
{
    pthread_mutex_lock(&k388_mu);
    for (int i = 0; i < 4096; i++)
        if (k388_t[i].ino == ino && k388_t[i].held) {
            k388_t[i].held = 0;
            flock(k388_t[i].fd, LOCK_UN);
            fprintf(stderr, "K388 grant ino=%llu\n", (unsigned long long)ino);
        }
    pthread_mutex_unlock(&k388_mu);
}

static void *k388_probe_main(void *arg)
{
    efs_ino_t ino = (efs_ino_t)(uintptr_t)arg;
    pid_t tid = (pid_t)syscall(SYS_gettid);
    char path[4096] = "";
    k388_tid(0, tid);
    DIR *d = opendir(k388_mnt()); /* stand-in: the test's files are in the root */
    for (struct dirent *e; d && (e = readdir(d));)
        if ((efs_ino_t)e->d_ino == ino) {
            snprintf(path, sizeof(path), "%s/%s", k388_mnt(), e->d_name);
            break;
        }
    if (d)
        closedir(d);
    int fd = path[0] ? open(path, O_RDONLY) : -1;
    if (fd < 0 || fsync(fd) != 0) {
        k388_note("probe-failed", ino);
        fprintf(stderr, "K388 probe-failed ino=%llu path=%s errno=%d\n", (unsigned long long)ino, path, errno);
        k388_release(ino);
    }
    if (fd >= 0)
        close(fd);
    k388_tid(tid, 0);
    return NULL;
}

/* K388_PROBE_PROC: the probe in a child process, which holds no /dev/fuse descriptor. */
static void *k388_proc_main(void *arg)
{
    efs_ino_t ino = (efs_ino_t)(uintptr_t)arg;
    char num[32];
    snprintf(num, sizeof(num), "%llu", (unsigned long long)ino);
    char *av[] = { "python3", "-I", "-c",
        "import os,sys; m=sys.argv[1]; n=[e.name for e in os.scandir(m) if e.inode()==int(sys.argv[2])][0]; "
        "os.fsync(os.open(m+'/'+n, os.O_RDONLY))", (char *)k388_mnt(), num, NULL };
    pid_t pid;
    int st = 0;
    if (posix_spawnp(&pid, "python3", NULL, NULL, av, environ) != 0) {
        k388_release(ino);
        return NULL;
    }
    k388_tid(0, pid);
    if (waitpid(pid, &st, 0) == pid && st != 0) {
        k388_note("probe-failed", ino);
        fprintf(stderr, "K388 probe-failed ino=%llu status=%d\n", (unsigned long long)ino, st);
        k388_release(ino);
    }
    k388_tid(pid, 0);
    return NULL;
}

static void k388_take(efs_ino_t ino)
{
    const char *dir = getenv("K388_TURN");
    int i, fd = -1;
    if (!dir)
        return;
    pthread_mutex_lock(&k388_mu);
    for (i = 0; i < 4096 && k388_t[i].ino && k388_t[i].ino != ino; i++)
        ;
    if (i < 4096 && !k388_t[i].ino) {
        char p[512];
        snprintf(p, sizeof(p), "%s/turn.%llu", dir, (unsigned long long)ino);
        k388_t[i].fd = open(p, O_CREAT | O_RDWR | O_CLOEXEC, 0600);
        k388_t[i].ino = ino;
    }
    if (i < 4096 && !k388_t[i].held)
        fd = k388_t[i].fd;
    pthread_mutex_unlock(&k388_mu);
    if (fd < 0)
        return;
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    while (flock(fd, LOCK_EX) != 0 && errno == EINTR) /* stand-in: no deadline */
        ;
    clock_gettime(CLOCK_MONOTONIC, &b);
    pthread_mutex_lock(&k388_mu);
    k388_t[i].held = 1;
    pthread_mutex_unlock(&k388_mu);
    fprintf(stderr, "K388 take ino=%llu waited_us=%lld\n", (unsigned long long)ino,
            (long long)(b.tv_sec - a.tv_sec) * 1000000 + (b.tv_nsec - a.tv_nsec) / 1000);
    pthread_t th;
    if (pthread_create(&th, NULL, getenv("K388_PROBE_PROC") ? k388_proc_main : k388_probe_main, (void *)(uintptr_t)ino) == 0)
        pthread_detach(th);
    else
        k388_release(ino);
}

'''
patch(w, 'int efs_fuse_write(fuse_ino_t ino, const char *buf, size_t size,', code, before=True)
t = open(w).read()
for fn in ('int efs_fuse_write(fuse_ino_t ino,', 'int efs_fuse_write_buf(fuse_ino_t ino,'):
    i = t.index(fn)
    a = '    fuse_interrupt_watch();\n'
    j = t.index(a, i) + len(a)
    t = t[:j] + '    k388_take((efs_ino_t)ino);\n' + t[j:]
open(w, 'w').write(t)

m = 'src/client/efs_fuse/main.c'
patch(m, 'static char g_mountpoint[EFS_MAX_PATH] = "/";\n', '''const char *k388_mnt(void) { return g_mountpoint; }
int k388_is_probe(pid_t tid);
void k388_release(efs_ino_t ino);
void k388_note(const char *what, efs_ino_t ino);
#define K388_FH 0x4b33383800000001ull
''')
for fn, body in (
    ('static void ll_open(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)\n{\n',
     '    if (k388_is_probe(fuse_req_ctx(req)->pid)) {\n        fi->fh = K388_FH;\n        fuse_reply_open(req, fi);\n        return;\n    }\n'),
    ('static void ll_flush(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)\n{\n',
     '    if (fi && fi->fh == K388_FH) {\n        fuse_reply_err(req, 0);\n        return;\n    }\n'),
    ('                     struct fuse_file_info *fi)\n{\n    EFS_METRIC_SCOPE(EM_FUSE_FSYNC);\n',
     '    if (k388_is_probe(fuse_req_ctx(req)->pid)) {\n        fprintf(stderr, "K388 probe-fsync ino=%llu pid=%d\\n", (unsigned long long)ino, (int)fuse_req_ctx(req)->pid);\n        k388_note("probe-fsync", (efs_ino_t)ino);\n        k388_release((efs_ino_t)ino);\n        fuse_reply_err(req, 0);\n        return;\n    }\n'),
):
    patch(m, fn, body)
patch('src/client/efs_fuse/ll_run.c',
      'void ll_release(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)\n{\n',
      '    if (fi && fi->fh == 0x4b33383800000001ull) { /* the probe\'s open */\n        fuse_reply_err(req, 0);\n        return;\n    }\n')
