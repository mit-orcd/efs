/* Bounded store-directory creation shared by the LSM and Raft disk. */
#ifndef EFS_MKDIR_H
#define EFS_MKDIR_H

#include "efs/common.h"
#include <errno.h>
#include <string.h>
#include <sys/stat.h>

/* Caller supplies its own path-sized scratch buffer. EEXIST is accepted even
 * for a terminal non-directory, matching the store open callers' contract.
 * Invalid lengths leave errno untouched; mkdir failures retain its errno. */
static inline int efs_mkdir_p(const char *path, char *buf, size_t capacity)
{
    size_t i, n = strlen(path);

    if (n == 0 || n >= capacity)
        return EFS_ERR_INVAL;
    memcpy(buf, path, n + 1);
    for (i = 1; i <= n; i++) {
        char c = buf[i];

        if (c != '/' && c != '\0')
            continue;
        buf[i] = '\0';
        if (mkdir(buf, 0755) != 0 && errno != EEXIST)
            return EFS_ERR_IO;
        buf[i] = c;
    }
    return EFS_OK;
}

#endif
