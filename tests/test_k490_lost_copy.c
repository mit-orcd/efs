/* K490 (red on devel): a member has found its copy of an acknowledged, unproven fragment gone, in the run that
 * stored it. fsync() must not count that copy: EIO with fewer than two copies left, else 0 only behind a degraded
 * mark for it.
 *
 * The real data_commit.c against the stub members of test_data_commit.c. A COMMIT names no fragment and its reply
 * carries only rc, the PUT verifier and the barrier history (handler.c, EFS_MSG_DATA_COMMIT), so the stub member
 * that lost a copy answers as before: same verifier. The fix gives it a way to say so (lose_copy()); the checks
 * here stay.
 * Run: make tests/test_k490_lost_copy && ./tests/test_k490_lost_copy */
#define main data_commit_main
#include "test_data_commit.c"
#undef main

/* Member `node` no longer has the fragment it acknowledged, and a GET has told it so. Today no answer changes. */
static void lose_copy(efs_node_id_t node) { (void)node; }

static int arm(const char *name, efs_ino_t ino, unsigned acked, efs_node_id_t lost, int want_rc, int want_marks)
{
    heal();
    assert(put(ino, 0, 1, 2, 3, acked) == EFS_OK);
    if (lost)
        lose_copy(lost);
    reset();
    int rc = efs_client_data_commit(ino), ok = rc == want_rc && marks == want_marks;
    printf("K490 %-34s fsync rc %d marks %d, want %d and %d: %s\n", name, rc, marks, want_rc, want_marks,
           ok ? "ok" : "FAIL");
    return !ok;
}

int main(void)
{
    for (int i = 1; i < NN; i++)
        epochs[i] = 101;
    int bad = 0;
    bad |= arm("all three stored (control)", 10, 7, 0, EFS_OK, 0);
    bad |= arm("two stored (control)", 11, 3, 0, EFS_OK, 0);
    bad |= arm("two stored, member 2 lost its copy", 12, 3, 2, EFS_ERR_IO, 0);
    bad |= arm("three stored, member 2 lost its copy", 13, 7, 2, EFS_OK, 1);
    printf("K490 %s\n", bad ? "FAIL" : "PASS");
    return bad;
}
