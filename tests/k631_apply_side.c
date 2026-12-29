/* K631: the publication apply side of test_k631_replay_zeros.py, on test_pub_stage.c's fixtures (real
 * efs_meta_apply_publish on a memory KV). One file, chunk 0: the confirmed full image is what setup() publishes. */
#define main pub_stage_main
#include "test_pub_stage.c"
#undef main

static struct fixture f;

/* A fresh store; the committed generation of the confirmed bytes. */
uint64_t k_setup(void)
{
    setup(&f);
    return gen_of(&f, 0);
}

uint64_t k_committed(void)
{
    return gen_of(&f, 0);
}

/* The product's shrink of the file to half a chunk; `seen`: the writer's next record carries the new content epoch. */
void k_truncate(int seen)
{
    CHECK(shrink(&f) == EFS_OK, "shrink");
    if (seen)
        CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "row");
}

/* The object a full image of ticket sequence `tag` is committed as: a record naming it is stored under it. */
uint64_t k_object_of(uint64_t tag)
{
    return G(0, tag);
}

/* The record's compare fields, as host_pub_pack_inner() copies them; `tag` is the ticket sequence (same session as
 * the confirmed image, admitted later). */
int k_apply(uint64_t base_gen, uint32_t delta_base_n, uint64_t delta_base_seq, uint32_t delta_off, uint32_t delta_len,
            uint64_t tag)
{
    struct efs_meta_pub p = pub_of(&f, 0, 0, tag);

    p.expected_gen = base_gen;
    p.delta_base_n = delta_base_n;
    p.delta_base_seq = delta_base_seq;
    p.delta_off = delta_off;
    p.delta_len = delta_len;
    if (delta_len) { /* pub_of() admitted a full image's ticket: a span names its own */
        struct efs_put_ticket t;
        p.put_id.seq = tag + 0x1000;
        p.publication_id = p.put_id;
        p.candidate_gen = G(0, tag + 0x1000);
        CHECK(efs_put_ticket_from_pub(&p, &t) == EFS_OK && efs_put_ticket_admit(f.kv, &t) == EFS_OK, "span ticket");
    }
    return efs_meta_apply_publish(f.kv, &p);
}
