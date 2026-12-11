/* K256 probe, LD_PRELOAD: time of every fdatasync()/fsync() by thread and by kind of file.
 * cc -O2 -shared -fPIC -o kpsync.so kpsync.c -lpthread -ldl */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <string.h>
#include <unistd.h>
#include "kp.h"
static const char *const kp_stage[KP_STAGES] = {"sync_raftlog", "sync_kvwal", "sync_applied", "sync_other"};
static int timed(int fd, const char *which)
{
    int (*real)(int) = (int (*)(int))dlsym(RTLD_NEXT, which);
    char link[64], path[512];
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, path, sizeof(path) - 1);
    path[n > 0 ? n : 0] = 0;
    int s = strstr(path, "/log/raft.log") ? 0 : strstr(path, "/kv/") ? 1 : strstr(path, "/applied.") ? 2 : 3;
    uint64_t t = kp_now();
    int rc = real(fd);
    kp_add(s, kp_now() - t);
    return rc;
}
int fdatasync(int fd) { return timed(fd, "fdatasync"); }
int fsync(int fd) { return timed(fd, "fsync"); }
