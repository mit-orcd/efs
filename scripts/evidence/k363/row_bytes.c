/* K363: live metadata KV bytes added by publishing 1024 128-KiB chunks of one
 * file, through the real apply path into an in-memory KV. Builds unchanged on
 * both sides of the change. From a built tree:
 *   cc -O2 -D_GNU_SOURCE -Iinclude scripts/evidence/k363/row_bytes.c libefs.a \
 *      -lpthread -lm -o /tmp/row_bytes && /tmp/row_bytes
 */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

#include "efs/kv.h"
#include "efs/meta_apply.h"

#define CHUNKS 1024

struct sum { uint64_t rows, key, val; };

static int add(void *u, const uint8_t *k, uint32_t klen, const uint8_t *v, uint32_t vlen)
{
    struct sum *s = u;
    (void)k;
    (void)v;
    s->rows++;
    s->key += klen;
    s->val += vlen;
    return 0;
}

int main(void)
{
    static const struct efs_meta_attrs at = {0, 0, 1}; /* root, time 1 */
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_meta_row r;
    struct efs_meta_pub p;
    struct sum a = {0}, b = {0};
    efs_ino_t ino = 0;

    assert(kv && efs_meta_apply_init(kv, 1) == EFS_OK);
    assert(efs_meta_apply_create_file(kv, &at, EFS_ROOT_INO, S_IFREG | 0644, "f", &ino) == EFS_OK);
    assert(efs_meta_apply_get_inode(kv, ino, &r) == EFS_OK);
    assert(efs_kv_scan(kv, add, &a) == EFS_OK);
    for (uint32_t ci = 0; ci < CHUNKS; ci++) {
        memset(&p, 0, sizeof(p));
        p.ino = ino;
        p.chunk_index = ci;
        p.new_size = (uint64_t)(ci + 1) * 131072;
        p.candidate_gen = 0xA000 + ci;
        p.coding_profile_id = EFS_META_PROFILE_K2F1;
        p.inode_gen = r.generation;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            p.ch.nodes[i] = (efs_node_id_t)(i + 1);
            p.ch.checksums[i][0] = (uint8_t)(0x10 + i);
        }
        assert(efs_meta_apply_publish(kv, &p) == EFS_OK);
    }
    assert(efs_kv_scan(kv, add, &b) == EFS_OK);
    printf("chunks %d: rows +%llu, key bytes +%llu, value bytes +%llu; per chunk key %.1f value %.1f total %.1f\n",
           CHUNKS, (unsigned long long)(b.rows - a.rows), (unsigned long long)(b.key - a.key),
           (unsigned long long)(b.val - a.val), (double)(b.key - a.key) / CHUNKS,
           (double)(b.val - a.val) / CHUNKS, (double)(b.key - a.key + b.val - a.val) / CHUNKS);
    efs_kv_mem_free(kv);
    return 0;
}
