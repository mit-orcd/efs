/* Investigation only: real data_commit.c, existing stub-node harness.
 * No FUSE, socket timeout, server, upload, or product instrumentation.
 * A withheld successful COMMIT models one outstanding barrier response.
 * Usage: cc -O0 -g -D_GNU_SOURCE -Iinclude -I. FILE -pthread -o OUT; OUT
 */
#define main existing_data_commit_test_main
#include "../../../tests/test_data_commit.c"
#undef main

static void case_run(const char *name, int with_record, int missing, unsigned delay_ms)
{
    heal(); reset(); deadline = 0;
    memset(commit_deadlines, 0, sizeof(commit_deadlines));
    assert(!live());
    for (int i = 1; i < NN; i++) epochs[i] = 101;
    if (with_record) assert(put(980, 0, 1, 2, 3, 7) == EFS_OK);
    if (missing) down[3] = 1;
    uint64_t start = mono_ms();
    reply_at[3] = start + delay_ms;
    printf("START case=%s mono_ms=%llu caller_deadline=%llu pending_stripes=%d delayed_node=3 reply_at=%llu\n",
           name, (unsigned long long)start, (unsigned long long)deadline, live(),
           (unsigned long long)reply_at[3]); fflush(stdout);
    struct fsync_thread f = {.ino = 980};
    assert(!pthread_create(&f.t, NULL, do_fsync, &f));
    while (!__atomic_load_n(&f.done, __ATOMIC_ACQUIRE)) {
        uint64_t now = mono_ms();
        printf("PROOF case=%s elapsed_ms=%llu sends=%d,%d,%d worker_deadlines=%llu,%llu,%llu done=0\n",
               name, (unsigned long long)(now-start),
               __atomic_load_n(&commits[1], __ATOMIC_ACQUIRE),
               __atomic_load_n(&commits[2], __ATOMIC_ACQUIRE),
               __atomic_load_n(&commits[3], __ATOMIC_ACQUIRE),
               (unsigned long long)__atomic_load_n(&commit_deadlines[1], __ATOMIC_ACQUIRE),
               (unsigned long long)__atomic_load_n(&commit_deadlines[2], __ATOMIC_ACQUIRE),
               (unsigned long long)__atomic_load_n(&commit_deadlines[3], __ATOMIC_ACQUIRE));
        fflush(stdout);
        assert(now-start < 65000); sleep(1);
    }
    assert(!pthread_join(f.t, NULL));
    uint64_t elapsed = mono_ms()-start;
    printf("END case=%s elapsed_ms=%llu rc=%d marks=%d remaining=%d caller_deadline=%llu\n",
           name, (unsigned long long)elapsed, f.rc, marks, live(), (unsigned long long)deadline);
    assert(f.rc == EFS_OK && !live() && !deadline);
    if (with_record && !missing && delay_ms) {
        assert(elapsed >= delay_ms);
        for (int i=1;i<=3;i++) assert(commit_deadlines[i]>=start+59000 && commit_deadlines[i]<=start+61000);
        assert(!marks);
    }
    if (missing) assert(marks == 1);
    fflush(stdout);
}
int main(void)
{
    alarm(90);
    case_run("healthy", 1, 0, 0);
    case_run("no-obligation", 0, 0, 40000);
    case_run("already-down", 1, 1, 0);
    case_run("barrier-reply-40s", 1, 0, 40000);
    puts("PASS: isolated barrier control-flow reproduction; live freeze attribution NOTRUN");
    return 0;
}
