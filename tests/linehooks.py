"""A clock for progress.c (EFS_WAIT_HOOKS) that a pool test can stop and move.

Real until fake_now is set; then a sleeper in a line ends only on a signal, and
`slept` counts sleeps, so a test orders itself on them instead of sleeping.
"""

C = r'''
#include <sched.h>
static uint64_t fake_now;            /* 0: the real clock */
static unsigned slept;
__attribute__((unused))
static uint64_t slept_until;          /* the time the last sleep asked to end at */
static __thread unsigned *slept_own; /* a thread's own count, if it set one */
uint64_t efs_wait_now_ms(void) {
    uint64_t f=__atomic_load_n(&fake_now,__ATOMIC_ACQUIRE);
    if (f) return f;
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC,&ts);
    return (uint64_t)ts.tv_sec*1000+ts.tv_nsec/1000000;
}
/* mu is progress.c's; it is held until the sleep begins. */
int efs_wait_sleep(pthread_cond_t *cv,pthread_mutex_t *mu,uint64_t until) {
    __atomic_store_n(&slept_until,until,__ATOMIC_RELEASE);
    __atomic_add_fetch(&slept,1,__ATOMIC_ACQ_REL);
    if (slept_own) __atomic_add_fetch(slept_own,1,__ATOMIC_ACQ_REL);
    if (!until || __atomic_load_n(&fake_now,__ATOMIC_ACQUIRE))
        return pthread_cond_wait(cv,mu);
    uint64_t now=efs_wait_now_ms(), ms=until>now?until-now:0;
#ifdef __APPLE__ /* progress.c's condition has no clock there */
    struct timespec at={(time_t)(ms/1000),(long)(ms%1000)*1000000L};
    return pthread_cond_timedwait_relative_np(cv,mu,&at);
#else
    struct timespec at={(time_t)(until/1000),(long)(until%1000)*1000000L};
    (void)ms;
    return pthread_cond_timedwait(cv,mu,&at);
#endif
}
#define SLEPT() __atomic_load_n(&slept,__ATOMIC_ACQUIRE)
#define UNTIL(cond) do { while (!(cond)) sched_yield(); } while (0)
/* Move the stopped clock and have every waiter in `cv` look at it; returns when
 * `stay` of them have slept again. The broadcast takes progress.c's lock, so
 * every sleep begun before it is counted, and none after it can begin while mu
 * is held. */
__attribute__((unused))
static void advance_line(pthread_mutex_t *mu,struct efs_cv *cv,uint64_t ms,unsigned stay) {
    pthread_mutex_lock(mu);
    __atomic_add_fetch(&fake_now,ms,__ATOMIC_ACQ_REL);
    efs_cv_broadcast(cv);
    unsigned before=SLEPT();
    pthread_mutex_unlock(mu);
    UNTIL(SLEPT()>=before+stay);
}
'''
