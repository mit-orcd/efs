/* Scratch linker instrumentation. One CSV row per observed FUSE callback. */
#define _GNU_SOURCE
#define FUSE_USE_VERSION 35
#include <errno.h>
#include <inttypes.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>
#include <fuse_lowlevel.h>
#include "efs/checksum.h"
#include "efs/erasure.h"
#include "efs/protocol.h"

enum bucket { FUSE_REPLY, CODEC, HASH, SEND, RECEIVE, WAIT, META, BUCKETS };
struct callback {
    uint64_t start, exclusive[BUCKETS], flush, commit;
    unsigned depth;
};
struct span { uint64_t start, children; unsigned depth; };
static __thread struct callback *current;
static __thread uint64_t nested[16];

static uint64_t now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000 + (uint64_t)t.tv_nsec;
}

static struct span begin(void)
{
    struct span s = {0};
    if (current && current->depth < sizeof(nested) / sizeof(nested[0])) {
        s.depth = current->depth++;
        s.children = nested[s.depth];
        s.start = now();
    }
    return s;
}

static uint64_t end(struct span s, int bucket)
{
    if (!s.start)
        return 0;
    uint64_t elapsed = now() - s.start;
    uint64_t child = nested[s.depth] - s.children;
    --current->depth;
    if (bucket >= 0) {
        current->exclusive[bucket] += elapsed - child;
        if (s.depth)
            nested[s.depth - 1] += elapsed;
    } else if (s.depth) {
        nested[s.depth - 1] += child;
    }
    return elapsed;
}

static void output(struct callback *c, char op, uint64_t ino, int64_t off, size_t size)
{
    uint64_t stop = now();
    char line[384];
    int saved = errno;
    int length = snprintf(line, sizeof(line),
        "A11WRAP,%c,%" PRIu64 ",%" PRId64 ",%zu,%" PRIu64 ",%" PRIu64
        ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64
        ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 "\n",
        op, ino, off, size, c->start, stop, c->exclusive[FUSE_REPLY],
        c->exclusive[CODEC], c->exclusive[HASH], c->exclusive[SEND],
        c->exclusive[RECEIVE], c->exclusive[WAIT], c->exclusive[META],
        c->flush, c->commit);
    current = NULL;
    if (length > 0 && (size_t)length < sizeof(line))
        (void)write(STDERR_FILENO, line, (size_t)length);
    errno = saved;
}

#define ROOT(name, args, invoke, operation, offset, length) \
    void __real_##name args; \
    void __wrap_##name args { \
        size_t requested = (length); \
        struct callback c = {.start = now()}; \
        current = &c; \
        __real_##name invoke; \
        output(&c, operation, ino, offset, requested); \
    }

ROOT(ll_read, (fuse_req_t r, fuse_ino_t ino, size_t n, off_t off, struct fuse_file_info *f),
     (r, ino, n, off, f), 'r', off, n)
ROOT(ll_write_buf_run, (fuse_req_t r, fuse_ino_t ino, struct fuse_bufvec *b, off_t off, struct fuse_file_info *f),
     (r, ino, b, off, f), 'w', off, fuse_buf_size(b))
ROOT(ll_write_run, (fuse_req_t r, fuse_ino_t ino, const char *b, size_t n, off_t off, struct fuse_file_info *f),
     (r, ino, b, n, off, f), 'w', off, n)
ROOT(ll_fsync_run, (fuse_req_t r, fuse_ino_t ino, int datasync, struct fuse_file_info *f),
     (r, ino, datasync, f), 'f', -1, 0)

#define WRAP(name, args, invoke, bucket) \
    int __real_##name args; \
    int __wrap_##name args { \
        struct span measured = begin(); \
        int rc = __real_##name invoke; \
        int saved = errno; \
        end(measured, bucket); \
        errno = saved; \
        return rc; \
    }

WRAP(fuse_reply_buf, (fuse_req_t r, const char *b, size_t n), (r, b, n), FUSE_REPLY)
WRAP(fuse_reply_iov, (fuse_req_t r, const struct iovec *b, int n), (r, b, n), FUSE_REPLY)
WRAP(fuse_reply_write, (fuse_req_t r, size_t n), (r, n), FUSE_REPLY)
WRAP(fuse_reply_err, (fuse_req_t r, int e), (r, e), FUSE_REPLY)
WRAP(efs_encode_chunk, (const uint8_t *p, size_t n, size_t sz, uint8_t *f[EFS_NUM_FRAGMENTS]),
     (p, n, sz, f), CODEC)
WRAP(efs_decode_chunk, (uint8_t *const f[EFS_NUM_FRAGMENTS], size_t sz, int a, int b,
     int m, uint8_t *p, size_t n), (f, sz, a, b, m, p, n), CODEC)
WRAP(efs_conn_send_msg, (struct efs_conn *c, uint8_t t, const void *p, uint32_t n),
     (c, t, p, n), SEND)
WRAP(efs_conn_send_msg_parts, (struct efs_conn *c, uint8_t t, const void *p, uint32_t n,
     const void *q, uint32_t m), (c, t, p, n, q, m), SEND)
WRAP(efs_conn_recv_msg, (struct efs_conn *c, uint8_t *t, void **p, uint32_t *n),
     (c, t, p, n), RECEIVE)
WRAP(efs_conn_recv_msg_into, (struct efs_conn *c, uint8_t *t, uint8_t *s, void *h,
     uint32_t n, void *p, uint32_t m), (c, t, s, h, n, p, m), RECEIVE)
WRAP(efs_conn_recv_put_reply, (struct efs_conn *c, uint8_t *t, uint8_t *s, uint8_t *p,
     uint64_t *e, uint64_t *a, struct efs_put_full *f), (c, t, s, p, e, a, f), RECEIVE)
WRAP(poll, (struct pollfd *p, nfds_t n, int timeout), (p, n, timeout), WAIT)

struct efs_inode;
struct efs_chunk_rec;
struct efs_ino_size_rec;
struct efs_report_pubid;
WRAP(efs_client_rpc_getattr, (efs_export_id_t x, efs_ino_t ino, struct efs_inode *a),
     (x, ino, a), META)
WRAP(efs_client_rpc_getchunks_fileid, (efs_export_id_t x, efs_ino_t ino, uint64_t g,
     uint32_t first, struct efs_chunk_rec *r, uint32_t *n, uint64_t *out),
     (x, ino, g, first, r, n, out), META)

WRAP(efs_client_rpc_report_dirty_pub, (efs_export_id_t x, const struct efs_chunk_rec *r,
     uint32_t n, const struct efs_ino_size_rec *i, uint32_t m, int sync,
     const struct efs_report_pubid *id), (x, r, n, i, m, sync, id), META)

void __real_efs_sum(const void *data, size_t length, uint8_t out[EFS_SUM_SIZE]);
void __wrap_efs_sum(const void *data, size_t length, uint8_t out[EFS_SUM_SIZE])
{
    struct span s = begin();
    __real_efs_sum(data, length, out);
    end(s, HASH);
}

int __real_efs_append_flush_report(const char *caller, efs_ino_t ino);
int __wrap_efs_append_flush_report(const char *caller, efs_ino_t ino)
{
    struct span s = begin();
    int rc = __real_efs_append_flush_report(caller, ino);
    uint64_t elapsed = end(s, -1);
    if (current)
        current->flush += elapsed;
    return rc;
}

int __real_efs_client_data_commit(efs_ino_t ino);
int __wrap_efs_client_data_commit(efs_ino_t ino)
{
    struct span s = begin();
    int rc = __real_efs_client_data_commit(ino);
    uint64_t elapsed = end(s, -1);
    if (current)
        current->commit += elapsed;
    return rc;
}
