#include "efs/store.h"
#include "server_internal.h"
#include <string.h>

/* K340: a fresh fragment skips the per-root access() walk, which grows with
 * the store count. Proof that no copy exists: the roots were formatted by this
 * start (fresh_roots: no fragment file predates the process) and the ticket's
 * seq is above every seq this process stored for its stream (a retry reuses
 * its ticket's seq; server_put_stream_first). Anything else (rebuild, retry,
 * duplicate, out-of-order seq, a restart) takes the stock walk. The retry of a
 * stream's PUT cannot overtake its predecessor: the PUT guard holds the same
 * fragment slot exclusively from before this check until the writer
 * returns, even while other slots share the session lock (K331). */

/* NVMe backend for the store vtable. ctx is struct efs_nvme_store bound
 * to an already-acquired export (handler holds the inflight ref). Every
 * fragment object is named by its chunk generation; generation 0 (the
 * pre-W1 `{ci}.{fi}` name) is refused, so a GET of it reads as absent. */

static int nvme_get(void *ctx, const struct efs_frag_id *id,
                    uint8_t *buf, uint32_t *len,
                    uint8_t sum[EFS_SUM_SIZE], int *sum_ok)
{
    struct efs_nvme_store *n = ctx;
    int dummy_ok = 0;
    uint8_t dummy_sum[EFS_SUM_SIZE];
    int *ok = sum_ok ? sum_ok : &dummy_ok;
    uint8_t *ck = sum ? sum : dummy_sum;

    int rc;

    if (!n || !n->s || !n->ex || !id || !len)
        return EFS_ERR_INVAL;
    if (id->export_id != n->ex->id || !id->chunk_generation)
        return EFS_ERR_INVAL;
    efs_tls_chunk_gen = id->chunk_generation;
    uint64_t start = efs_iostats_measure_us();
    rc = server_read_fragment_with_sum(n->s, n->ex, id->ino, id->chunk_index,
                                       id->fragment_index, buf, len, ck, ok);
    efs_iostats_add(EFS_IOSTAT_DISK_READ, rc == EFS_OK ? *len : 0,
                    efs_iostats_measure_us() - start, rc != EFS_OK);
    efs_tls_chunk_gen = 0;
    return rc;
}

/* efs-bench links this file without put_fence.c and has no ticket stream: the symbol is weak there. */
#ifdef EFS_BENCH_BUILD
#pragma weak server_put_stream_first
#define FIRST_PROVEN() (server_put_stream_first != NULL)
#else
#define FIRST_PROVEN() 1
#endif
static int nvme_put(void *ctx, const struct efs_frag_id *id,
                    const uint8_t *buf, uint32_t len,
                    const uint8_t sum[EFS_SUM_SIZE])
{
    struct efs_nvme_store *n = ctx;
    int rc;

    if (!n || !n->s || !n->ex || !id || (len > 0 && !buf))
        return EFS_ERR_INVAL;
    if (id->export_id != n->ex->id || !id->chunk_generation)
        return EFS_ERR_INVAL;
    const struct efs_put_first_ctx *st = efs_tls_put_first_ctx;
    efs_tls_first_write_proof = n->s->fresh_roots && st && !efs_ino_is_meta_table(id->ino) &&
        FIRST_PROVEN() && server_put_stream_first(st->uuid, st->epoch, st->shard, st->seq);
    efs_tls_chunk_gen = id->chunk_generation;
    if (sum)
        rc = server_write_fragment_with_sum(n->s, n->ex, id->ino,
                                            id->chunk_index,
                                            id->fragment_index, buf, len,
                                            sum);
    else
        rc = server_write_fragment_sync(n->s, n->ex, id->ino, id->chunk_index,
                                        id->fragment_index, buf, len);
    efs_tls_chunk_gen = 0;
    efs_tls_first_write_proof = 0;
    return rc;
}

static int nvme_del(void *ctx, const struct efs_frag_id *id)
{
    struct efs_nvme_store *n = ctx;

    if (!n || !n->s || !n->ex || !id)
        return EFS_ERR_INVAL;
    if (id->export_id != n->ex->id || !id->chunk_generation)
        return EFS_ERR_INVAL;
    efs_tls_chunk_gen = id->chunk_generation;
    int rc = server_unlink_fragment_files(n->s, n->ex, id->ino, id->chunk_index,
                                 id->fragment_index);
    efs_tls_chunk_gen = 0;
    return rc;
}

static int nvme_del_if_sum(void *ctx, const struct efs_frag_id *id,
                           const uint8_t expect_sum[EFS_SUM_SIZE])
{
    struct efs_nvme_store *n = ctx;
    int rc;

    if (!n || !n->s || !n->ex || !id || !expect_sum)
        return EFS_ERR_INVAL;
    if (id->export_id != n->ex->id || !id->chunk_generation)
        return EFS_ERR_INVAL;
    efs_tls_chunk_gen = id->chunk_generation;
    rc = server_delete_fragment_if_sum(n->s, n->ex, id->ino,
                                       id->chunk_index, id->fragment_index,
                                       expect_sum);
    efs_tls_chunk_gen = 0;
    return rc;
}

static void nvme_destroy(void *ctx)
{
    (void)ctx; /* stack-bound; caller owns s/ex */
}

static const struct efs_store_ops nvme_ops = {
    .get = nvme_get,
    .put = nvme_put,
    .del = nvme_del,
    .del_if_sum = nvme_del_if_sum,
    .destroy = nvme_destroy,
};

void efs_store_nvme_bind(struct efs_store *st, struct efs_nvme_store *ctx,
                         struct efsd_server *s, struct efs_export *ex)
{
    ctx->s = s;
    ctx->ex = ex;
    st->ops = &nvme_ops;
    st->ctx = ctx;
}
