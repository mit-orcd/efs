/* Directory helpers for peer tables and full-server fragment paths. */
#include "server_internal.h"
#include "storage_port.h"
#include "efs/telemetry.h"
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* mkdir -p, leaf first. `path` is writable and is restored before return.
 * The top-down walk did mkdir("/data1"), mkdir("/data1/06"), ... on every
 * new fragment directory: 9 304 mkdir for 2 360 fragment writes in one
 * 120 s window, 8 176 of them EEXIST (Sep 29, fcstor003). An existing
 * tree now costs one mkdir; only a missing parent recurses. */
static void make_dir_up(char *path)
{
    char *slash;

    if (mkdir(path, 0755) == 0 || errno == EEXIST)
        return;
    if (errno != ENOENT)
        return;
    slash = strrchr(path, '/');
    if (!slash || slash == path)
        return;
    *slash = '\0';
    make_dir_up(path);
    *slash = '/';
    (void)mkdir(path, 0755);
}

static void make_dir(const char *path)
{
    size_t n = strlen(path) + 1;
    char *tmp = malloc(n);
    if (!tmp)
        return;
    memcpy(tmp, path, n);
    make_dir_up(tmp);
    free(tmp);
}

void make_dir_for_file_hint(const char *path, int force)
{
    /* Skip full mkdir walk when the parent dir matches the last one we
     * successfully created on this thread (sequential chunk PUTs share
     * chunk>>10 dirs). */
    static __thread char last_parent[8192];
    const char *slash = strrchr(path, '/');
    size_t plen = 0;
    if (slash && slash > path)
        plen = (size_t)(slash - path);
    if (!force && plen > 0 && plen < sizeof(last_parent) && last_parent[0] &&
        strncmp(last_parent, path, plen) == 0 && last_parent[plen] == '\0')
        return;

    size_t n = strlen(path) + 1;
    char *tmp = malloc(n);
    if (!tmp)
        return;
    memcpy(tmp, path, n);

    char *last_slash = strrchr(tmp, '/');
    if (last_slash) {
        *last_slash = '\0';
        make_dir(tmp);
        if (plen > 0 && plen < sizeof(last_parent)) {
            memcpy(last_parent, path, plen);
            last_parent[plen] = '\0';
        }
    }
    free(tmp);
}

void make_dir_for_file(const char *path)
{
    make_dir_for_file_hint(path, 0);
}
