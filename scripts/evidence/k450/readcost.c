/* One capability check's /proc reads, timed: the two functions are caller_capable's, cut from support.c.
   Args: PID (a process in a user namespace). Build: gcc -O2 readcost.c */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <sys/types.h>
#define CAP_DAC_READ_SEARCH 2
struct fuse_ctx { uid_t uid; gid_t gid; pid_t pid; };
static struct fuse_ctx C;
static const struct fuse_ctx *ll_ctx(void) { return &C; }
static int proc_id_mapped(pid_t pid, const char *map, long long id)
{
    char path[64], line[128];
    snprintf(path, sizeof(path), "/proc/%ld/%s", (long)pid, map);
    FILE *f = fopen(path, "r");
    if (!f)
        return -1;
    int found = 0;
    while (!found && fgets(line, sizeof(line), f)) {
        unsigned long long inside, outside, count;
        if (sscanf(line, "%llu %llu %llu", &inside, &outside, &count) != 3)
            continue;
        if (id < 0)
            found = !inside && !outside && count == 4294967295ull;
        else
            found = (unsigned long long)id >= outside && (unsigned long long)id - outside < count;
    }
    fclose(f);
    return found;
}
int caller_capable(int cap, long long uid, long long gid)
{
    const struct fuse_ctx *ctx = ll_ctx();
    if (!ctx)
        return 0;
    if (ctx->pid <= 0)
        return ctx->uid == 0;
    char path[64], line[256];
    snprintf(path, sizeof(path), "/proc/%ld/status", (long)ctx->pid);
    FILE *f = fopen(path, "r");
    if (!f)
        return ctx->uid == 0;
    unsigned long long caps = 0, fsuid = 0, fsgid = 0, skip;
    int have = 0;
    while (fgets(line, sizeof(line), f)) {
        if (sscanf(line, "Uid: %llu %llu %llu %llu", &skip, &skip, &skip, &fsuid) == 4)
            have |= 1;
        else if (sscanf(line, "Gid: %llu %llu %llu %llu", &skip, &skip, &skip, &fsgid) == 4)
            have |= 2;
        else if (sscanf(line, "CapEff: %llx", &caps) == 1)
            have |= 4;
    }
    fclose(f);
    if (have != 7)
        return ctx->uid == 0;
    if (fsuid != ctx->uid || fsgid != ctx->gid || !(caps >> cap & 1))
        return 0;
    int mapped = 1;
    if (uid < 0 && gid < 0)
        mapped = proc_id_mapped(ctx->pid, "uid_map", -1);
    if (mapped > 0 && uid >= 0)
        mapped = proc_id_mapped(ctx->pid, "uid_map", uid);
    if (mapped > 0 && gid >= 0)
        mapped = proc_id_mapped(ctx->pid, "gid_map", gid);
    return mapped < 0 ? ctx->uid == 0 : mapped;
}

int main(int argc, char **argv)
{
    C.pid = atoi(argv[1]); C.uid = getuid(); C.gid = getgid();
    struct timespec a, b;
    int n = 20000, yes = 0;
    clock_gettime(CLOCK_MONOTONIC, &a);
    for (int i = 0; i < n; i++)
        yes += caller_capable(CAP_DAC_READ_SEARCH, C.uid, C.gid);
    clock_gettime(CLOCK_MONOTONIC, &b);
    printf("granted %d of %d; one check (status, uid_map, gid_map) %.1f us\n", yes, n,
           ((b.tv_sec - a.tv_sec) * 1e9 + (b.tv_nsec - a.tv_nsec)) / n / 1e3);
    return argc != 2;
}
