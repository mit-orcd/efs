#!/usr/bin/env python3
# K388 EXPERIMENT, scratch tree only, apply after proto2.py: the stand-in turn holds byte ranges, not the file. The rule
# is model.py's R2, nothing else. Each WRITE request takes [off, off+len) as an OFD lock on K388_TURN/turn.<ino> (one
# open file description per mount, so a mount never conflicts with itself). An O_APPEND request takes [size-1, inf),
# size read from K388_TURN/size.<ino> (kept by every request and ftruncate()), then gives byte size-1 back, so it waits
# for any range that reaches the end and holds from the end on. ftruncate() takes the whole file. A mount drops its
# range before a truncate, before a write that does not start where its last request ended, before an append while the
# range holds no append, and when its probe returns. A waiter leaves K388_TURN/want.<ino>.<pid>.<tid>.<from>.<to>.<ns>:
# the holder probes only then (K388_POLL_MS), and a mount that holds no range waits behind an earlier waiter for an
# overlapping one. A writeback request (mmap) takes and waits for nothing.
def patch(path, anchor, new, before=False):
    t = open(path).read()
    assert t.count(anchor) >= 1, anchor
    open(path, 'w').write(t.replace(anchor, new + anchor if before else anchor + new, 1))


w = 'src/client/efs_fuse/write.c'
t = open(w).read()
assert 'k388_watch_main' in t, 'apply proto2.py first'
a = t.index('void k388_take(efs_ino_t ino)\n{\n')
b = t.index('int efs_fuse_write(fuse_ino_t ino,', a)
t = t[:a] + r'''static long long k388_last[4096]; /* end of this mount's last request on the file */
static char k388_app[4096];       /* its range holds an append's bytes */

static long long k388_size(efs_ino_t ino, long long end, int set)
{
    char p[512];
    snprintf(p, sizeof(p), "%s/size.%llu", getenv("K388_TURN"), (unsigned long long)ino);
    int fd = open(p, O_CREAT | O_RDWR | O_CLOEXEC, 0600);
    long long s = 0;
    flock(fd, LOCK_EX);
    if (pread(fd, &s, sizeof(s), 0) != sizeof(s))
        s = 0;
    if (set || end > s) {
        s = end;
        (void)!pwrite(fd, &s, sizeof(s), 0);
    }
    close(fd);
    return s;
}

/* Is another mount queued for a range that overlaps [from, to)? */
static int k388_queued(efs_ino_t ino, long long from, long long to, long long since)
{
    char pre[64];
    int n = snprintf(pre, sizeof(pre), "want.%llu.", (unsigned long long)ino), hit = 0, pid, tid;
    long long s, e, at;
    DIR *d = opendir(getenv("K388_TURN"));
    for (struct dirent *de; d && !hit && (de = readdir(d));)
        if (!strncmp(de->d_name, pre, n) && sscanf(de->d_name + n, "%d.%d.%lld.%lld.%lld", &pid, &tid, &s, &e, &at) == 5)
            hit = pid != (int)getpid() && at < since && s < to && from < e;
    if (d)
        closedir(d);
    return hit;
}

static int k388_lock(int fd, short type, long long from, long long to, int cmd)
{
    struct flock l = {.l_type = type, .l_whence = SEEK_SET, .l_start = from, .l_len = to == LLONG_MAX ? 0 : to - from};
    return fcntl(fd, cmd, &l);
}

/* len < 0: ftruncate() to off. */
void k388_range(efs_ino_t ino, long long off, long long len, int append)
{
    const char *dir = getenv("K388_TURN");
    int i, fd, held;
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
    fd = k388_t[i].fd;
    held = k388_t[i].held;
    int drop = held && (len < 0 || (append ? !k388_app[i] : off != k388_last[i]));
    pthread_mutex_unlock(&k388_mu);
    if (drop) {
        k388_lock(fd, F_UNLCK, 0, LLONG_MAX, F_OFD_SETLK);
        held = 0;
    }
    char want[640] = "";
    struct timespec a, b;
    int waited = 0;
    long long from, to, since = LLONG_MAX, placed = 0;
    clock_gettime(CLOCK_MONOTONIC, &a);
    for (;;) {
        long long size = append ? k388_size(ino, 0, 0) : 0;
        from = len < 0 ? 0 : append ? (size ? size - 1 : 0) : off;
        to = len < 0 || append ? LLONG_MAX : off + len;
        int queued = !held && k388_queued(ino, from, to, since);
        if (!queued && k388_lock(fd, F_WRLCK, from, to, F_OFD_SETLK) == 0) {
            if (!append || k388_size(ino, 0, 0) == size) {
                placed = size;
                if (append && !held && size)
                    k388_lock(fd, F_UNLCK, size - 1, size, F_OFD_SETLK);
                break;
            }
            if (!held)
                k388_lock(fd, F_UNLCK, 0, LLONG_MAX, F_OFD_SETLK);
            continue;
        }
        if (!want[0]) {
            struct timespec w;
            clock_gettime(CLOCK_MONOTONIC, &w);
            since = (long long)w.tv_sec * 1000000000 + w.tv_nsec;
            snprintf(want, sizeof(want), "%s/want.%llu.%d.%d.%lld.%lld.%lld", dir, (unsigned long long)ino, (int)getpid(),
                     (int)syscall(SYS_gettid), from, to, since);
            int wf = open(want, O_CREAT | O_WRONLY | O_CLOEXEC, 0600);
            if (wf >= 0)
                close(wf);
            waited = 1;
        }
        usleep(50);
    }
    if (want[0])
        unlink(want);
    clock_gettime(CLOCK_MONOTONIC, &b);
    if (len < 0)
        k388_size(ino, off, 1);
    else
        k388_size(ino, (append ? placed : off) + len, 0);
    if (waited)
        fprintf(stderr, "K388 wait ino=%llu waited_us=%lld\n", (unsigned long long)ino,
                (long long)(b.tv_sec - a.tv_sec) * 1000000 + (b.tv_nsec - a.tv_nsec) / 1000);
    pthread_mutex_lock(&k388_mu);
    k388_t[i].held = 1;
    k388_last[i] = len < 0 ? -1 : (append ? placed : off) + len;
    k388_app[i] = append || (held && k388_app[i]);
    unsigned long long epoch = held ? k388_epoch[i] : ++k388_epoch[i];
    pthread_mutex_unlock(&k388_mu);
    if (held)
        return; /* its watcher still runs */
    struct k388_watch_arg *arg = malloc(sizeof(*arg));
    pthread_t th;
    *arg = (struct k388_watch_arg){ino, i, epoch};
    if (pthread_create(&th, NULL, k388_watch_main, arg) == 0)
        pthread_detach(th);
    else
        k388_release(ino);
}

void k388_take(efs_ino_t ino) /* ftruncate() through proto2's hook */
{
    k388_range(ino, 0, -1, 0);
}

''' + t[b:]
# the holder looks for any waiter on the file
a = t.index('    char p[512];\n    k388_want(p, sizeof(p), w.ino);')
b = t.index('    return (getenv("K388_PROBE_PROC")', a)
t = t[:a] + '''    long us = (long)(atof(getenv("K388_POLL_MS") ? getenv("K388_POLL_MS") : "1") * 1000);
    for (;;) {
        pthread_mutex_lock(&k388_mu);
        int live = k388_t[w.i].held && k388_epoch[w.i] == w.epoch;
        pthread_mutex_unlock(&k388_mu);
        if (!live)
            return NULL;
        if (k388_queued(w.ino, 0, LLONG_MAX, LLONG_MAX))
            break;
        usleep(us);
    }
''' + t[b:]
t = t.replace('static void *k388_watch_main(void *arg)\n{', 'static int k388_queued(efs_ino_t ino, long long from, long long to, long long since);\n\nstatic void *k388_watch_main(void *arg)\n{', 1)
# release drops every range
old = 'flock(k388_t[i].fd, LOCK_UN);'
assert old in t
t = t.replace(old, 'fcntl(k388_t[i].fd, F_OFD_SETLK, &(struct flock){.l_type = F_UNLCK, .l_whence = SEEK_SET});', 1)
t = t.replace('#include <dirent.h>\n', '#include <dirent.h>\n#include <limits.h>\n', 1)
for fn, args in (('int efs_fuse_write(fuse_ino_t ino,', 'offset, size'), ('int efs_fuse_write_buf(fuse_ino_t ino,', 'offset, fuse_buf_size(buf)')):
    i = t.index(fn)
    j = t.index('    k388_take((efs_ino_t)ino);\n', i)
    t = t[:j] + '    if (!fi || !fi->writepage)\n        k388_range((efs_ino_t)ino, %s, fi && (fi->flags & O_APPEND));\n' % args + t[j + len('    k388_take((efs_ino_t)ino);\n'):]
open(w, 'w').write(t)
