/* K490 (red on devel): a member has found its copy of an acknowledged, unproven fragment gone, in the run that
 * stored it. fsync() must not count that copy: EIO with fewer than two copies left, else 0 only behind a degraded
 * mark for it.
 *
 * The real data_commit.c against the stub members of test_data_commit.c. A member that lost a copy answers ABSENT
 * to a DATA_PROVE of it (as server_store_prove does) and, as the design page of K490 proposes, counts the find in
 * its COMMIT reply's reserved word. Today's client reads neither: it never asks. The two "verifier changed" arms
 * are the route today's client does have, and pass.
 * Run: make tests/test_k490_lost_copy && ./tests/test_k490_lost_copy */
#define main data_commit_main
#include "test_data_commit.c"
#undef main

/* marks < 0: not checked (with one copy stored and lost the sweep also probes the never-acknowledged slot). */
static int arm(const char *name, efs_ino_t ino, unsigned acked, efs_node_id_t lost, int new_verifier, int want_rc,
               int want_marks)
{
    heal();
    /* The publication's own mark stands for a slot that was never acknowledged. */
    mark_rc = acked == 7 ? EFS_OK : EFS_ERR_STALE;
    assert(put(ino, 0, 1, 2, 3, acked) == EFS_OK);
    if (lost) {
        prove_verdict[lost] = EFS_PROVE_ABSENT;
        finds[lost]++; /* a member's count never goes back in a run */
        epochs[lost] += new_verifier;
    }
    reset();
    int asked = prove_calls[2], rc = efs_client_data_commit(ino);
    int ok = rc == want_rc && (want_marks < 0 || marks == want_marks);
    printf("K490 %-52s fsync rc %d marks %d proves %d, want rc %d%s: %s\n", name, rc, marks,
           prove_calls[2] - asked, want_rc, want_marks < 0 ? "" : want_marks ? " and 1 mark" : " and no mark",
           ok ? "ok" : "FAIL");
    return !ok;
}

int main(void)
{
    for (int i = 1; i < NN; i++)
        epochs[i] = 101;
    int bad = 0;
    bad |= arm("all three stored (control)", 10, 7, 0, 0, EFS_OK, 0);
    bad |= arm("two stored (control)", 11, 3, 0, 0, EFS_OK, -1);
    bad |= arm("two stored, member 2 lost its copy", 12, 3, 2, 0, EFS_ERR_IO, -1);
    bad |= arm("three stored, member 2 lost its copy", 13, 7, 2, 0, EFS_OK, 1);
    bad |= arm("two stored, lost, verifier changed (today's route)", 14, 3, 2, 1, EFS_ERR_IO, -1);
    bad |= arm("three stored, lost, verifier changed (today's route)", 15, 7, 2, 1, EFS_OK, 1);
    /* A count raised for nothing (the copy is there): read back once, proven, fsync 0. */
    heal();
    mark_rc = EFS_OK;
    assert(put(16, 0, 1, 2, 3, 7) == EFS_OK);
    prove_verdict[2] = EFS_PROVE_PROVEN;
    finds[2]++;
    reset();
    int asked = prove_calls[2], rc = efs_client_data_commit(16);
    int ok = rc == EFS_OK && !marks && prove_calls[2] - asked == 1;
    printf("K490 %-52s fsync rc %d marks %d proves %d, want rc 0, 1 prove: %s\n", "count raised, copy there", rc,
           marks, prove_calls[2] - asked, ok ? "ok" : "FAIL");
    bad |= !ok;
    /* Three stored, member 2 lost its copy, member 3 away: one proven copy, EIO. Member 3 answers again and the
     * rebuild restores the lost slot and clears the member's mark. The next fsync() asks for that copy again, returns
     * 0 and writes no mark: the slot is whole, and a client's mark would say it is not. */
    heal();
    mark_rc = EFS_OK;
    assert(put(17, 0, 1, 2, 3, 7) == EFS_OK);
    prove_verdict[2] = EFS_PROVE_ABSENT;
    finds[2]++;
    fail_net[3] = 1;
    reset();
    rc = efs_client_data_commit(17);
    fail_net[3] = 0;
    prove_verdict[2] = EFS_PROVE_PROVEN; /* the rebuilt copy */
    int first = rc, first_marks = marks, proves = prove_calls[2];
    reset();
    rc = efs_client_data_commit(17);
    ok = first == EFS_ERR_IO && !first_marks && rc == EFS_OK && !marks && prove_calls[2] - proves == 1;
    printf("K490 %-52s fsync rc %d marks %d, then rc %d marks %d proves %d, want -1/0 then 0/0, 1 prove: %s\n",
           "lost with a member away, then healed", first, first_marks, rc, marks, prove_calls[2] - proves,
           ok ? "ok" : "FAIL");
    bad |= !ok;
    /* Two stored, one lost: one copy exists anywhere. Nothing can rebuild it, so it stays EIO. */
    heal();
    mark_rc = EFS_ERR_STALE;
    assert(put(18, 0, 1, 2, 3, 3) == EFS_OK);
    prove_verdict[2] = EFS_PROVE_ABSENT;
    finds[2]++;
    first = efs_client_data_commit(18);
    rc = efs_client_data_commit(18);
    ok = first == EFS_ERR_IO && rc == EFS_ERR_IO;
    printf("K490 %-52s fsync rc %d then %d, want -1 then -1: %s\n", "one copy left anywhere", first, rc,
           ok ? "ok" : "FAIL");
    bad |= !ok;
    /* The way out: the range is written again (a new object; the old one is superseded) and fsync() returns 0, with
     * member 3 still away (the new stripe is degraded) and with it back. The stub names an object by (ino, ci), so
     * the rewrite is recorded under ci 1. */
    for (int back = 0; back < 2; back++) {
        efs_ino_t ino = 19 + back;
        heal();
        mark_rc = EFS_ERR_STALE;
        assert(put(ino, 0, 1, 2, 3, 3) == EFS_OK);
        prove_verdict[2] = EFS_PROVE_ABSENT;
        finds[2]++;
        first = efs_client_data_commit(ino);
        fail_net[3] = !back;
        assert(put(ino, 1, 1, 2, 3, back ? 7 : 3) == EFS_OK);
        /* The old copy stays lost (node 2 still answers ABSENT): only "superseded" may end the EIO. */
        int queried = object_queries;
        object_rc = EFS_OK;
        object_live = 0;
        mark_rc = EFS_ERR_NOT_FOUND;
        rc = efs_client_data_commit(ino);
        int again = efs_client_data_commit(ino);
        object_rc = EFS_ERR_NET;
        object_live = 1;
        ok = first == EFS_ERR_IO && rc == EFS_OK && again == EFS_OK && object_queries > queried;
        printf("K490 %-52s fsync rc %d, rewritten: %d then %d, want -1, 0, 0: %s\n",
               back ? "one copy lost, then rewritten, member 3 back" : "one copy lost, then rewritten, member 3 down",
               first, rc, again, ok ? "ok" : "FAIL");
        bad |= !ok;
    }
    /* The other way out: the file is truncated past the lost chunk (open(O_TRUNC), ftruncate(0), or to a length at or
     * below the chunk's start). The server masks the chunk at once (tests/test_meta_apply.c "truncate masks the
     * view"), so the object reads as gone and the next fsync() drops the record: 0. The "verifier changed" route is
     * the standing EIO today's client can have; "lost" is K490's. */
    for (int absent = 0; absent < 2; absent++) {
        efs_ino_t ino = 21 + absent;
        heal();
        mark_rc = EFS_ERR_STALE;
        assert(put(ino, 0, 1, 2, 3, 3) == EFS_OK);
        if (absent) {
            prove_verdict[2] = EFS_PROVE_ABSENT;
            finds[2]++;
        } else {
            epochs[2]++;
        }
        first = efs_client_data_commit(ino);
        int held = live();
        object_rc = EFS_OK;
        object_live = 0;
        mark_rc = EFS_ERR_NOT_FOUND;
        rc = efs_client_data_commit(ino);
        object_rc = EFS_ERR_NET;
        object_live = 1;
        ok = first == EFS_ERR_IO && rc == EFS_OK && held - live() == 1;
        printf("K490 %-52s fsync rc %d, truncated: %d, records dropped %d, want -1, 0, 1: %s\n",
               absent ? "one copy lost, then truncated" : "lost by verifier change, then truncated", first, rc,
               held - live(), ok ? "ok" : "FAIL");
        bad |= !ok;
    }
    printf("K490 %s\n", bad ? "FAIL" : "PASS");
    return bad;
}
