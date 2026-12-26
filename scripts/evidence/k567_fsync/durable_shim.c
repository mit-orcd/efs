/* Preload for red.py. After each successful fdatasync of raft.log, a KV wal or applied.*, $K567_DIR keeps the file's
 * content as it was when the call was made: what a power cut is sure to leave. While $K567_DIR/hold exists, an
 * fdatasync of raft.log does not return. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static unsigned long seq_next;
static struct { char name[128]; unsigned long seq; } done[64];

static void copy(int in, const char *to)
{
    static __thread char buf[1 << 16];
    int out = open(to, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    off_t off = 0;
    ssize_t n;
    if (out < 0 || in < 0) abort();
    while ((n = pread(in, buf, sizeof(buf), off)) > 0) {
        if (write(out, buf, (size_t)n) != n) abort();
        off += n;
    }
    close(out);
}

int fdatasync(int fd)
{
    static int (*real)(int);
    const char *dir = getenv("K567_DIR");
    char link[64], path[512], name[128], tmp[768], to[768], hold[768];
    ssize_t n;
    if (!real) real = (int (*)(int))dlsym(RTLD_NEXT, "fdatasync");
    if (!dir) return real(fd);
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    n = readlink(link, path, sizeof(path) - 1);
    if (n <= 0) return real(fd);
    path[n] = 0;
    const char *base = strrchr(path, '/') + 1;
    int log = !strcmp(base, "raft.log");
    if (!log && strncmp(base, "wal", 3) && strncmp(base, "applied", 7)) return real(fd);
    snprintf(hold, sizeof(hold), "%s/hold", dir);
    while (log && access(hold, F_OK) == 0) usleep(20000);
    /* one name per path */
    size_t k = 0;
    for (const char *p = path + 1; *p; p++) if (k + 1 < sizeof(name)) name[k++] = *p == '/' ? '%' : *p;
    name[k] = 0;
    if (strlen(path) - 1 >= sizeof(name)) { /* keep the tail: it is the part that differs */
        snprintf(name, sizeof(name), "%s", "");
        const char *t = path + strlen(path) - (sizeof(name) - 1);
        for (k = 0; t[k]; k++) name[k] = t[k] == '/' ? '%' : t[k];
        name[k] = 0;
    }
    pthread_mutex_lock(&mu);
    unsigned long seq = ++seq_next;
    pthread_mutex_unlock(&mu);
    snprintf(tmp, sizeof(tmp), "%s/%s.tmp%lu", dir, name, seq);
    int in = open(link, O_RDONLY);
    copy(in, tmp);
    close(in);
    int rc = real(fd);
    pthread_mutex_lock(&mu);
    int i = 0;
    while (i < 64 && done[i].name[0] && strcmp(done[i].name, name)) i++;
    if (i == 64) abort();
    if (rc == 0 && seq > done[i].seq) {
        snprintf(done[i].name, sizeof(done[i].name), "%s", name);
        done[i].seq = seq;
        snprintf(to, sizeof(to), "%s/%s.durable", dir, name);
        if (rename(tmp, to)) abort();
        snprintf(to, sizeof(to), "%s/%s.path", dir, name);
        FILE *f = fopen(to, "w");
        if (!f) abort();
        fputs(path, f);
        fclose(f);
    } else
        unlink(tmp);
    pthread_mutex_unlock(&mu);
    return rc;
}
