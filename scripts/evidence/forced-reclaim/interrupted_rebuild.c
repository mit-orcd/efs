/* What a stop during the reclaim journal's rebuild leaves for the next start. One node's store code, no cluster, no
 * Raft host (the unit harness's oracle answers "is this inode dead"). Prints what it sees; asserts only the setup.
 *
 * Build beside tests/test_reclaim (Linux, a built tree):
 *   make tests/test_reclaim
 *   $(make -s -n -B tests/test_reclaim | grep -e '-o tests/test_reclaim ' |
 *     sed 's|-o tests/test_reclaim tests/test_reclaim.c|-Itests -o /tmp/interrupted_rebuild scripts/evidence/forced-reclaim/interrupted_rebuild.c|')
 *   TMPDIR=<disk directory> /tmp/interrupted_rebuild stop|crash|none */
#define main reclaim_fixture_main
#include "test_reclaim.c"
#undef main

static void see(const char *when)
{
    struct efs_reclaim_status st;
    server_reclaim_status(&S, &st);
    printf("%-34s fail_closed=%u recovering=%u records=%llu recovered=%llu dirs 9100=%d 9101=%d 9102=%d "
           "used=%llu fragments, pending=%llu\n", when, st.fail_closed, st.recovering,
           (unsigned long long)st.journal_records, (unsigned long long)st.recovered, inode_dir_exists(9100),
           inode_dir_exists(9101), inode_dir_exists(9102),
           (unsigned long long)(used() / EFS_FRAGMENT_SIZE), (unsigned long long)(pending() / EFS_FRAGMENT_SIZE));
}

/* 9100: dead, accepted into the journal, not deleted. 9101: dead, never journalled here. 9102: live. */
static void prepare(void)
{
    boot();
    assert(!put(9100, 0, 0));
    assert(!put(9101, 0, 1));
    assert(!put(9102, 0, 0));
    rj.hold = 1;
    accept_range(9100, 1, EFS_OK);
    see("before the damage");
    fflush(stdout);
    _exit(0);
}

static const char *how;

/* The first start with a damaged journal; the rebuild waits for the Raft host, as it does at every start. */
static void damaged_start(void)
{
    ndead = 2;
    dead_set[0] = 9100;
    dead_set[1] = 9101;
    __atomic_store_n(&host_active, 0, __ATOMIC_RELEASE);
    boot();
    see("start with a damaged journal");
    printf("  PUT of live 9102: rc=%d (EFS_ERR_IO=%d)\n", put(9102, 1, 0), EFS_ERR_IO);
    if (!strcmp(how, "none")) { /* the control: let the rebuild run */
        __atomic_store_n(&host_active, 1, __ATOMIC_RELEASE);
        wait_readmitted();
        wait_drained();
        see("rebuild finished");
    }
    fflush(stdout);
    if (!strcmp(how, "crash"))
        _exit(0);
    server_reclaim_shutdown(&S);
    see("after server_reclaim_shutdown()");
    fflush(stdout);
    _exit(0);
}

static void next_start(void)
{
    ndead = 2;
    dead_set[0] = 9100;
    dead_set[1] = 9101;
    __atomic_store_n(&host_active, 1, __ATOMIC_RELEASE);
    boot();
    see("next start, at once");
    sleep(5);
    see("next start, 5 s later");
    printf("  PUT rc: live 9102 %d, dead 9100 %d, dead 9101 %d (EFS_ERR_STALE=%d)\n", put(9102, 2, 0),
           put(9100, 1, 0), put(9101, 1, 0), EFS_ERR_STALE);
    server_reclaim_shutdown(&S);
    fflush(stdout);
    _exit(0);
}

int main(int argc, char **argv)
{
    assert(argc == 2 && (!strcmp(argv[1], "stop") || !strcmp(argv[1], "crash") || !strcmp(argv[1], "none")));
    how = argv[1];
    setvbuf(stdout, NULL, _IOLBF, 0);
    efs_test_path(roots[0], sizeof(roots[0]), "efs-rj-a-XXXXXX");
    efs_test_path(roots[1], sizeof(roots[1]), "efs-rj-b-XXXXXX");
    assert(efs_test_mkdtemp(roots[0]) && efs_test_mkdtemp(roots[1]));
    assert(!posix_memalign((void **)&body, 4096, EFS_FRAGMENT_SIZE));
    memset(body, 0x61, EFS_FRAGMENT_SIZE);
    memset(sum, 0x62, sizeof(sum));
    printf("case %s\n", how);
    run("prepare", prepare, 1);
    char path[8192];
    last_seg(path, sizeof(path), NULL);
    int fd = open(path, O_RDWR);
    uint8_t x;
    assert(fd >= 0 && pread(fd, &x, 1, 20) == 1);
    x ^= 0xff; /* one byte of the segment header: verification fails */
    assert(pwrite(fd, &x, 1, 20) == 1 && !close(fd));
    run("first start", damaged_start, 1);
    run("second start", next_start, 1);
    printf("roots left for the caller to delete: %s %s\n", roots[0], roots[1]);
    return 0;
}
