/* K548: replace a member's metadata engine with an empty one that takes both groups' images at the next start. */
#ifndef EFS_KV_REBUILD_H
#define EFS_KV_REBUILD_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* The durable "import begun, not finished" row of one group (raft_host.c). Outside every group's keys. */
static inline void efs_import_mark_key(uint8_t group, uint8_t key[7])
{
    memcpy(key, "\xff\xffimpt", 6);
    key[6] = group;
}

/* mdraft holds an unfinished rebuild: the server must not start. 1 yes, 0 no, -1 cannot tell. */
int efs_kv_rebuild_pending(const char *mdraft);

/* Offline, with the member's process stopped (owner.lock is taken, EFS_ERR_BUSY if it runs). Run again after any
 * interruption. On a failure err says why; nothing of the old engine is ever removed. */
int efs_kv_rebuild(const char *mdraft, char *err, size_t errlen);

#endif
