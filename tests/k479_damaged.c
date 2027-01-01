/* K479: a missing slot, silent damage to an acknowledged slot, and one good
 * fragment. Use the real client sweep and test_data_commit's three members.
 * Manual red test: make red-k479. */
#define main data_commit_main
#include "test_data_commit.c"
#undef main

static int arm(efs_ino_t ino, int damage, int detected)
{
    /* Slot 0 was never stored. Publication has already marked it missing.
     * The member refuses a mark for a different slot of this same object
     * (efs_meta_apply_degraded_mark). There is no rebuild during the call. */
    const unsigned acked = 6, published = 7 ^ acked;
    const unsigned char expected[3] = {0x12, 0x34, 0x26};
    unsigned char stored[3] = {0, 0x34, 0x26};
    heal();
    reset();
    mark_rc = EFS_ERR_STALE;
    assert(put(ino, 0, 1, 2, 3, acked) == EFS_OK);
    struct stripe *s = stripe_find(ino, 0, ino * 1000);
    assert(s && s->published && s->state[0] == FRAG_MISSING &&
           s->state[1] == FRAG_PENDING && s->state[2] == FRAG_PENDING);

    if (damage) stored[1] ^= 1;
    unsigned good = 0;
    for (unsigned i = 0; i < 3; i++) {
        int valid = (acked & (1u << i)) && stored[i] == expected[i];
        good += valid;
        prove_verdict[i + 1] = valid ? EFS_PROVE_PROVEN : EFS_PROVE_ABSENT;
    }
    if (detected) finds[2]++; /* positive control: K490 forces readback */
    assert(good == (damage ? 1u : 2u));

    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    int rc = efs_client_data_commit(ino);
    efs_wait_scope_leave(&scope);
    /* Apply the observed request to the stub metadata, just as the member
     * treats a different missing bit on an already marked object. */
    unsigned mask = published;
    if (marks) {
        assert(mark_ino == ino && mark_ci == 0 && mark_fi == 1 && mark_node == 2);
        if (mark_rc == EFS_OK) mask = 1u << mark_fi;
        else assert(mark_rc == EFS_ERR_STALE);
    }
    printf("K479 good=%u detected=%d commit=%d,%d,%d prove=%d,%d,%d "
           "fsync_rc=%d mark_before=%u mark_after=%u mark_requests=%d pending=%d\n",
           good, detected, commits[1], commits[2], commits[3], prove_calls[1],
           prove_calls[2], prove_calls[3], rc, published, mask, marks, live());
    assert(!commits[1] && commits[2] && commits[3]);
    assert(mask == 1);
    if (damage && !detected && rc == EFS_OK) assert(!marks && !live());
    if (!damage) return rc != EFS_OK || live() || marks;
    if (detected) assert(prove_calls[2] && marks);
    return rc != EFS_ERR_IO || !stripe_find(ino, 0, ino * 1000);
}

int main(void)
{
    for (int i = 1; i <= 3; i++) epochs[i] = 101;
    int control = arm(4790, 0, 0);
    int red = arm(4791, 1, 0);
    /* Use a fresh inode. A correct client may still hold the failed stripe. */
    control |= arm(4792, 1, 1);
    if (control) return 2;
    if (red) fprintf(stderr, "FAIL K479: one good fragment must give EIO and retain the obligation\n");
    return red;
}
