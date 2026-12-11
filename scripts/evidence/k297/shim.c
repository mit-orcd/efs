/* K297 reproduction only: LD_PRELOAD into one efsd. $K297_DIR holds:
 *   read-match    "<skip> <substring>": the (skip+1)th pread() of a file whose
 *                 path contains substring creates read-held (the path), waits
 *                 for read-release, then logs the link count it read from.
 *   unlink-match  substring: the first matching unlink() creates unlink-held
 *                 (the path), then waits until read-held or unlink-release.
 * Every unlink() of the held file logs one line to the file `events`. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static char held[PATH_MAX];
static int seen;

static const char *at(const char *name, char *buf)
{
    snprintf(buf, PATH_MAX, "%s/%s", getenv("K297_DIR"), name);
    return buf;
}
static int exists(const char *name) { char p[PATH_MAX]; return !access(at(name, p), F_OK); }
static void put(const char *name, const char *mode, const char *text)
{
    char p[PATH_MAX];
    FILE *f = fopen(at(name, p), mode);
    if (f) { fprintf(f, "%s\n", text); fclose(f); }
}
static void nap(void) { struct timespec t = {0, 20000000}; nanosleep(&t, NULL); }

static void before_read(int fd)
{
    char p[PATH_MAX], match[PATH_MAX], link[64], path[PATH_MAX];
    int skip, mine = 0;
    if (!getenv("K297_DIR")) return;
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, path, sizeof(path) - 1);
    if (n < 0) return;
    path[n] = 0;
    pthread_mutex_lock(&mu);
    FILE *f = fopen(at("read-match", p), "r");
    if (f) {
        if (fscanf(f, "%d %4095s", &skip, match) == 2 && strstr(path, match) &&
            !held[0] && seen++ == skip) {
            strcpy(held, path);
            mine = 1;
        }
        fclose(f);
    }
    pthread_mutex_unlock(&mu);
    if (!mine) return;
    put("read-held", "w", path);
    for (int i = 0; i < 15000 && !exists("read-release"); i++) nap();
    struct stat st;
    char line[PATH_MAX + 64];
    snprintf(line, sizeof(line), "read resumes nlink=%ld %s",
             fstat(fd, &st) ? -1L : (long)st.st_nlink, path);
    put("events", "a", line);
}

ssize_t pread(int fd, void *buf, size_t n, off_t off)
{
    static ssize_t (*real)(int, void *, size_t, off_t);
    if (!real) real = (ssize_t (*)(int, void *, size_t, off_t))dlsym(RTLD_NEXT, "pread");
    if (!off) before_read(fd);
    return real(fd, buf, n, off);
}
ssize_t pread64(int fd, void *buf, size_t n, off_t off) { return pread(fd, buf, n, off); }

int unlink(const char *path)
{
    static int (*real)(const char *);
    static int used;
    if (!real) real = (int (*)(const char *))dlsym(RTLD_NEXT, "unlink");
    if (!getenv("K297_DIR")) return real(path);
    char p[PATH_MAX], match[PATH_MAX];
    int mine = 0;
    pthread_mutex_lock(&mu);
    FILE *f = fopen(at("unlink-match", p), "r");
    if (f) {
        if (fscanf(f, "%4095s", match) == 1 && strstr(path, match) && !used)
            mine = used = 1;
        fclose(f);
    }
    pthread_mutex_unlock(&mu);
    if (mine) {
        put("unlink-held", "w", path);
        /* Bounded: with the fix the proof waits on the guard this thread holds. */
        for (int i = 0; i < 500 && !exists("read-held") && !exists("unlink-release"); i++) nap();
    }
    int rc = real(path), e = errno;
    pthread_mutex_lock(&mu);
    int ours = held[0] && !strcmp(held, path);
    pthread_mutex_unlock(&mu);
    if (ours) {
        char line[PATH_MAX + 64];
        snprintf(line, sizeof(line), "unlink rc=%d errno=%d released=%d %s", rc, rc ? e : 0,
                 exists("read-release"), path);
        put("events", "a", line);
    }
    errno = e;
    return rc;
}
