#ifndef EFS_FUSE_INTERNAL_H
#define EFS_FUSE_INTERNAL_H

/* Shared by every C file of src/client/efs_fuse/: the includes, the open
 * description handle, the per-request thread-local and the few helpers
 * every handler calls. Each area declares its own interface in <area>.h
 * next to its owner, with the ownership, lock, lifetime and failure
 * contract at the top; a file includes only the areas it calls. */

#include "efs/settings.h"
#include "../../common/parse_host_port.h"
#include "efs/cli_help.h"
#define FUSE_USE_VERSION 312

#include "../client_internal.h"
#include "efs/put_ticket.h"
#include "efs/session.h"
#include "efs/common.h"
#include "efs/write_extent.h"
#include <limits.h>
#include "efs/network.h"
#include "efs/protocol.h"
#include "efs/command_path.h"
#include "efs/kv_key.h"
#include "efs/log_ts.h"
#include "efs/version.h"
#include "efs/placement.h"
#include "efs/checksum.h"
#include "efs/erasure.h"
#include "efs/rdma.h"
#include <stdio.h>
#include <stdlib.h>
#ifdef __GLIBC__
#include <malloc.h>
#endif
#include <stdint.h>
#include <string.h>
#include <pthread.h>
#include <fuse_lowlevel.h>
#include <fuse_opt.h>
#include <errno.h>

/* K517: the one EBUSY a program may see (the .find fetch limit); ll_reply_err() turns every other EBUSY into EIO. */
#define EFS_ERRNO_FIND_LIMIT (EBUSY | 0x1000)
#include <unistd.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include "../../common/recorder_stop.h"
#include "../../common/recorder_start.h"
#include <sys/statvfs.h>
#include <poll.h>
#include <time.h>
#include <fcntl.h> /* FALLOC_FL_KEEP_SIZE (_GNU_SOURCE) */
#include <sys/file.h>
#include <limits.h>
#include <signal.h>
#include <execinfo.h>
#include <dirent.h>
#include <sys/syscall.h>
#include <sched.h>

struct efs_file_handle {
    struct efs_file_delegation *delegation;
    efs_ino_t ino;
    uint64_t flock_owner;
    uint64_t shared_cookie, shared_revision, shared_inode_revision, shared_epoch; /* protected by delegation mu */
    int flock_owner_known; /* inode edge stripe protects owner binding */
    int read_only; /* opened O_RDONLY: it has no write of its own for close() to report (K285) */
    struct efs_wb_description *errors;
    char *snapshot; /* Immutable virtual-file bytes owned by this open. */
    size_t snapshot_len;
    struct efs_read_seq seq; /* read-ahead state of this open (K401) */
};

/* Set by the ll_* body for the request it serves (ll_run.c); ll_ctx()
 * (support.c) reads uid/gid from it. NULL outside a handler. */
extern __thread fuse_req_t t_req;
/* write.c: a SIGKILL, and no other signal, ends the waits of the request being served; both are called inside its
 * wait scope. */
void fuse_kill_watch(void);
int fuse_req_killed(fuse_req_t req);
int fuse_interrupt_end(int rc);

/* Helpers every handler calls: the handle behind fi->fh (support.c),
 * the monotonic clock (support.c), the virtual-inode kind (support.c),
 * and the two errno mappings (support.c, namespace.c). */
struct efs_file_handle *efs_file_handle(const struct fuse_file_info *fi);
efs_ino_t efs_file_ino(const struct fuse_file_info *fi, efs_ino_t fallback);
uint64_t stats_now_ms(void);
int virt_kind(fuse_ino_t ino);
int fuse_stat_errno(int rc);
int fuse_stat_errno_create(int rc, const char *stage, efs_ino_t parent, const char *name);
void fuse_open_eio_note(efs_ino_t ino, int rc);
int open_gone_errno(int rc, efs_ino_t ino);
int fuse_open_step_errno(int rc, const char *stage, efs_ino_t parent, const char *name);
void fuse_create_eio_note(const char *stage,efs_ino_t parent,const char *name,const char *what,int val);
int efs_rc_to_errno(int rc);

#endif
