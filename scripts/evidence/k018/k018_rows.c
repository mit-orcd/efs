/* K018 gate helper (test code): what metadata names and what a store holds, with full fragment sums.
 *   k018_rows rows HOST:PORT INO...   one line per stored object of each inode's chunks:
 *                                     obj INO CI base|span GEN LEN N0 N1 N2 SUM0 SUM1 SUM2   (or: packed INO CI)
 *   k018_rows frags STORE             one line per regular file under STORE/data:
 *                                     frag KIND OBJECT CI GEN FI PLEN SUM ok|BADSUM PATH      (or: bad PATH)
 * Build in a built tree: cc -O2 -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 \
 *   scripts/evidence/k018/k018_rows.c libefs.a -lpthread -lm -ldl -libverbs -o k018_rows */
#include <ftw.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "efs/checksum.h"
#include "efs/frag_record.h"
#include "efs/packed_segment.h"
#include "efs/protocol.h"
#include "efs/network.h"
#include "parse_host_port.h"

static void hex(const uint8_t *s)
{
    for (unsigned i = 0; i < EFS_SUM_SIZE; i++)
        printf("%02x", s[i]);
}

static void object(uint64_t ino, uint32_t ci, const char *kind, uint64_t gen, uint32_t len,
                   const efs_node_id_t *nodes, const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE])
{
    printf("obj %" PRIu64 " %u %s %" PRIu64 " %u %u %u %u", ino, ci, kind, gen, len,
           (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2]);
    for (unsigned f = 0; f < EFS_NUM_FRAGMENTS; f++) {
        putchar(' ');
        hex(sums[f]);
    }
    putchar('\n');
}

static int rows(const char *ep, const char *ino_text)
{
    char host[256];
    uint16_t port;
    if (efs_parse_host_port(ep, host, sizeof(host), &port) != 0)
        return -1;
    struct efs_msg_inode_getchunks req;
    memset(&req, 0, sizeof(req));
    req.ino = (efs_ino_t)strtoull(ino_text, NULL, 0);
    req.max = EFS_GETCHUNKS_MAX;
    for (;;) {
        int fd = efs_connect_declared(host, port);
        uint8_t type = 0;
        void *reply = NULL;
        uint32_t len = 0;
        if (fd < 0)
            return -1;
        if (efs_send_msg(fd, EFS_MSG_INODE_GETCHUNKS, &req, sizeof(req)) != 0 ||
            efs_recv_msg(fd, &type, &reply, &len) != 0 || type != EFS_MSG_INODE_GETCHUNKS_REPLY ||
            efs_getchunks_reply_len_ok(reply, len) != EFS_OK) {
            free(reply);
            close(fd);
            return -1;
        }
        close(fd);
        struct efs_msg_inode_getchunks_reply *r = reply;
        if (r->status != 0) {
            fprintf(stderr, "getchunks status=%u\n", r->status);
            free(reply);
            return -1;
        }
        for (uint32_t i = 0; i < r->count; i++) {
            const struct efs_chunk_rec *c = &r->recs[i];
            static const efs_node_id_t none[EFS_NUM_FRAGMENTS];
            if (c->publish_flags & EFS_CHUNK_REC_F_PACKED) {
                struct efs_pack_ref ref;
                if (efs_pack_ref_decode(c->packed_ref, sizeof(c->packed_ref), &ref) != EFS_OK) {
                    free(reply);
                    return -1;
                }
                printf("packed %" PRIu64 " %u %" PRIu64 " %" PRIu64 " %u %u %u %u", (uint64_t)req.ino,
                       c->chunk_index, ref.segment_id, ref.segment_generation, ref.geometry,
                       (unsigned)c->nodes[0], (unsigned)c->nodes[1], (unsigned)c->nodes[2]);
                for (unsigned f = 0; f < EFS_NUM_FRAGMENTS; f++) {
                    putchar(' ');
                    hex(c->checksums[f]);
                }
                putchar('\n');
            } else if (memcmp(c->nodes, none, sizeof(none)) || c->chunk_generation)
                object(req.ino, c->chunk_index, "base", c->chunk_generation, 0, c->nodes, c->checksums);
            for (uint32_t d = 0; d < c->delta_base_n && d < EFS_CHUNK_DELTA_MAX; d++)
                if (c->deltas[d].len)
                    object(req.ino, c->chunk_index, "span", c->deltas[d].generation, c->deltas[d].len,
                           c->deltas[d].nodes, c->deltas[d].checksums);
        }
        uint32_t count = r->count;
        uint32_t last = count ? r->recs[count - 1].chunk_index : 0;
        free(reply);
        if (count < req.max)
            return 0;
        req.start = last + 1;
    }
}

static int frag(const char *path, const struct stat *st, int type, struct FTW *ftw)
{
    (void)ftw;
    if (type != FTW_F)
        return 0;
    FILE *f = fopen(path, "rb");
    uint8_t rec[EFS_FRAG_RECORD_BYTES], sum[EFS_SUM_SIZE], got[EFS_SUM_SIZE];
    struct efs_frag_ident id;
    long off[2] = { (long)st->st_size - (long)EFS_FRAG_RECORD_BYTES, (long)st->st_size - 4096 };
    for (unsigned i = 0; f && i < 2; i++) {
        if (off[i] < 0 || fseek(f, off[i], SEEK_SET) || fread(rec, 1, sizeof(rec), f) != sizeof(rec) ||
            efs_frag_record_parse(rec, sizeof(rec), &id, sum) != EFS_OK || id.payload_len != (uint32_t)off[i])
            continue;
        void *data = malloc(id.payload_len);
        if (!data || fseek(f, 0, SEEK_SET) || fread(data, 1, id.payload_len, f) != id.payload_len)
            exit(2);
        efs_sum(data, id.payload_len, got);
        free(data);
        printf("frag %u %" PRIu64 " %u %" PRIu64 " %u %u ", id.kind, id.object, id.chunk_index,
               id.generation, id.fragment_index, id.payload_len);
        hex(sum);
        printf(" %s %s\n", memcmp(sum, got, sizeof(sum)) ? "BADSUM" : "ok", path);
        fclose(f);
        return 0;
    }
    printf("bad %s\n", path);
    if (f)
        fclose(f);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc >= 4 && !strcmp(argv[1], "rows")) {
        for (int i = 3; i < argc; i++)
            if (rows(argv[2], argv[i])) {
                fprintf(stderr, "rows %s: failed\n", argv[i]);
                return 1;
            }
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "frags")) {
        char data[4096];
        snprintf(data, sizeof(data), "%s/data", argv[2]);
        return nftw(data, frag, 32, FTW_PHYS) ? 1 : 0;
    }
    fprintf(stderr, "usage: k018_rows rows HOST:PORT INO... | frags STORE\n");
    return 2;
}
