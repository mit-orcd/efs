/* K396 unit: D64 clock of a call's wait, on the real progress.c and bufpool.c.
 * Built with -DEFS_WAIT_HOOKS: the clock (efs_wait_now_ms) and the one blocking
 * sleep (efs_wait_sleep) are stubs here; everything else is the source.
 * Run with argv[1] = "i" (room wait, then upload wait), "control" (no grant, no
 * ack: the wait still ends) or "ii" (publish wait, acks on the file from another
 * thread). Exit 0 = invariant holds (green),
 * 1 = the wait ends before D64 allows (red), 2 = harness error. */
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "src/client/progress.c"   /* stubs below replace only the clock and the sleep */
#include "src/client/bufpool.c"

/* ---- stubs: the clock, the net deadline, the sleep ---- */
static uint64_t fake_ms;               /* the stepped clock, in ms */
uint64_t efs_wait_now_ms(void) { return fake_ms; }
uint64_t efs_net_deadline_ms(void) { return 0; }   /* no RPC deadline in this unit */
void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
int efs_rdma_zc_region_add(void *p, size_t n) { (void)p; (void)n; return 0; }
int efs_client_rpc_past_deadline(void) { return 0; }

/* A scripted event at a time on the clock: another thread's ack, run with the
 * sleeper's mutex released, as that thread would run it. */
struct ev { uint64_t at; void (*fn)(void); };
static struct ev script[16];
static int nev, next_ev;
static struct efs_buf_pressure_waiter *grant_for;   /* case i: the waiter the grant wakes */
static uint64_t sleep_until_seen[64];
static int nsleep;

/* The one blocking sleep of efs_wait_cond. Scripted events at or before `until`
 * run first (the clock steps to each). Returns ETIMEDOUT when the clock reaches
 * `until`, or 0 after an event so the caller sleeps again on the same until. */
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until)
{
    (void)cv;
    if (nsleep < 64) sleep_until_seen[nsleep++] = until;
    if (next_ev < nev && (!until || script[next_ev].at <= until)) {
        struct ev e = script[next_ev++];
        if (e.at > fake_ms) fake_ms = e.at;
        pthread_mutex_unlock(mu);   /* wait_cond sleeps holding state_mu: the other thread takes it */
        e.fn();
        pthread_mutex_lock(mu);
        return ETIMEDOUT;      /* woken by the event: the clock is at it */
    }
    if (until > fake_ms) fake_ms = until;
    return ETIMEDOUT;
}

/* ---- case i: the room wait is granted at 20 s; the upload wait then starts ---- */
static void grant_room(void)
{
    /* the head's turn comes (efs_buf_pressure_end sets head->changed): the waiter wakes */
    pthread_mutex_lock(&g_bp_mu);
    g_live = 0;                        /* the room is there now */
    if (grant_for) grant_for->changed = 1;
    pthread_mutex_unlock(&g_bp_mu);
}

static int case_i(void)
{
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);       /* the write() call: its record is s.own */
    fake_ms = 1000;                    /* the write starts at 1 s (0 would read as 'no stall') */
    pthread_once(&g_bp_once, buf_init);
    g_live = g_hard;                   /* the pool is full: the request does not fit */
    struct efs_buf_pressure_waiter wa;
    efs_buf_pressure_begin(&wa);       /* efs_wait_begin at t=0 */
    efs_buf_pressure_need(1u << 20, 0);
    if (efs_buf_reserve_request(1u << 20, 0) != EFS_ERR_BUSY) return 2;
    /* the room wait: slept at t=0 with until 30 s; granted at 20 s */
    script[0] = (struct ev){ 21000, grant_room };
    nev = 1; next_ev = 0;
    grant_for = &wa;
    if (efs_buf_pressure_wait(0) != EFS_OK) return 2;
    if (efs_buf_reserve_request(1u << 20, 0) != 0) return 2;   /* granted */
    efs_buf_pressure_end(&wa);
    /* the upload wait: begins at the grant, t=21 s, no ack yet. Its own B (D64)
     * runs from its own start: 21 s + 30 s = 51 s. */
    fake_ms = 21000;
    struct efs_wait up;
    efs_wait_begin(&up);
    uint64_t until = efs_wait_until(&up, NULL);
    efs_wait_scope_leave(&s);
    printf("K396 case i: room wait began at 1000 ms, granted at 21000 ms; upload wait begins at 21000 ms\n");
    printf("K396 case i: upload wait ends at %llu ms (D64: 51000 ms = its own start + 30 s)\n",
           (unsigned long long)until);
    return until >= 51000 ? 0 : 1;
}

/* ---- case ii: a publish wait on the holders of the publication slot ----
 * The holder's record gets no event; the acks come from another thread's record
 * and the file stamp. The waiter's source is the holder, as write.c's
 * pub_get_locked (write.c:1468-1470) uses pub_holders_locked. */
static struct efs_progress holder_rec;   /* idle holder of the slot */
static struct efs_progress ack_thread;   /* the thread that processed the acks */
static void ack_on_file(void)
{
    efs_file_stored(7);                  /* write.c:5032: the file, not the holder */
    efs_progress_event(&ack_thread);     /* write.c:5031/5034: the acking thread's record */
}

static int case_ii(void)
{
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    fake_ms = 0;
    static struct efs_cv pub_cv;
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    efs_cv_init(&pub_cv);
    memset(&holder_rec, 0, sizeof(holder_rec));
    memset(&ack_thread, 0, sizeof(ack_thread));
    /* acks on the file at 5, 10, 15, 20, 25 s, each from the ack thread */
    for (int i = 0; i < 5; i++) { script[i] = (struct ev){ (uint64_t)(5000 * (i + 1)), ack_on_file }; }
    nev = 5; next_ev = 0;
    struct efs_progress holders;
    efs_progress_set(&holders, &pub_cv);
    /* the silent holder: its record gets no event, so the set carries none */
    struct efs_wait w;
    efs_wait_begin(&w);
    int rc = 0;
    pthread_mutex_lock(&mu);
    for (;;) {
        efs_wait_moved(&w, 0);
        rc = efs_wait_cond(&w, &pub_cv, &mu, &holders, 0);
        if (rc != EFS_OK) break;
        if (fake_ms >= 60000) break;   /* guard: a wait with progress would sleep on */
    }
    pthread_mutex_unlock(&mu);
    efs_wait_scope_leave(&s);
    printf("K396 case ii: acks on file at 5..25 s (file stamp, ack thread record); holder silent\n");
    printf("K396 case ii: publish wait ended at %llu ms with rc=%d (rc %d = BUSY-type end)\n",
           (unsigned long long)fake_ms, rc, EFS_ERR_BUSY);
    /* D64: the wait may not end at 30 s while acks on this file came at 25 s. */
    return fake_ms >= 30000 && fake_ms < 55000 && rc == EFS_ERR_BUSY ? 1 : 0;
}

/* ---- control (D64's other direction): woken every 5 s with no room and no ack.
 * The room wait ends at its own start + 30 s, and a later wait still starts from
 * that stall. A renewal at the wake instead of the grant would go red here. */
static void wake_no_room(void)
{
    pthread_mutex_lock(&g_bp_mu);
    if (grant_for) grant_for->changed = 1;
    pthread_mutex_unlock(&g_bp_mu);
}

static int case_control(void)
{
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    fake_ms = 1000;
    pthread_once(&g_bp_once, buf_init);
    g_live = g_hard;
    struct efs_buf_pressure_waiter wa;
    efs_buf_pressure_begin(&wa);
    efs_buf_pressure_need(1u << 20, 0);
    for (int i = 0; i < 12; i++) script[i] = (struct ev){ (uint64_t)(6000 + 5000 * i), wake_no_room };
    nev = 12; next_ev = 0;
    grant_for = &wa;
    int rc = EFS_OK;
    while (rc == EFS_OK && fake_ms < 90000) {
        efs_buf_pressure_reset();
        if (efs_buf_reserve_request(1u << 20, 0) != EFS_ERR_BUSY) return 2;
        rc = efs_buf_pressure_wait(0);
    }
    uint64_t ended = fake_ms;
    efs_buf_pressure_end(&wa);
    struct efs_wait up;
    efs_wait_begin(&up);
    uint64_t until = efs_wait_until(&up, NULL);
    efs_wait_scope_leave(&s);
    printf("K396 control: room wait ended at %llu ms rc=%d; next wait ends at %llu ms (both 31000 expected)\n",
           (unsigned long long)ended, rc, (unsigned long long)until);
    return rc == EFS_ERR_BUSY && ended == 31000 && until == 31000 ? 0 : 1;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    int r = !strcmp(argv[1], "i") ? case_i() : !strcmp(argv[1], "ii") ? case_ii() :
            !strcmp(argv[1], "control") ? case_control() : 2;
    if (r == 0) printf("K396 %s: green\n", argv[1]);
    else if (r == 1) printf("K396 %s: red (wait ends before D64 allows)\n", argv[1]);
    return r;
}
