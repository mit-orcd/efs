/* Peer identities and addresses are shared by both server modes. */
#include "server_internal.h"
#include "storage_port.h"
#include "efs/telemetry.h"
#include <errno.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void server_format_storage_paths(const struct efsd_server *s, char *buf, size_t buflen)
{
    if (!buf || buflen == 0)
        return;
    buf[0] = '\0';
    if (!s)
        return;
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    size_t off = 0;
    for (uint32_t i = 0; i < n; i++) {
        const char *p = (s->storage_path_count > 0) ? s->storage_paths[i]
                                                    : s->storage_path;
        if (!p || !*p)
            continue;
        int wrote;
        if (off == 0)
            wrote = snprintf(buf + off, buflen - off, "%s", p);
        else
            wrote = snprintf(buf + off, buflen - off, ",%s", p);
        if (wrote < 0 || (size_t)wrote >= buflen - off)
            break;
        off += (size_t)wrote;
    }
}
