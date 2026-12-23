/* K408: which clock each condition variable was made with, and how long a deadline lasts on it once
 * the wall clock has moved by step_ms. No real clock is touched. The test redirects
 * pthread_cond_init and pthread_condattr_setclock to these before the product source. Linux only. */
#ifndef K408_FAKE_CLOCK_H
#define K408_FAKE_CLOCK_H
#include <assert.h>
#include <pthread.h>
#include <time.h>

static struct { pthread_cond_t *cv; clockid_t id; } k408_conds[8192];
static unsigned k408_nconds;
static pthread_condattr_t *k408_attr;
static clockid_t k408_attr_clock;

__attribute__((unused)) static int k408_setclock(pthread_condattr_t *a, clockid_t id)
{
    k408_attr = a;
    k408_attr_clock = id;
    return pthread_condattr_setclock(a, id);
}

/* A variable never seen here (a static initialiser) is on CLOCK_REALTIME. */
static unsigned k408_slot(pthread_cond_t *cv)
{
    unsigned i = 0;
    while (i < k408_nconds && k408_conds[i].cv != cv)
        i++;
    return i;
}

/* Only variables off the default clock take a slot: a sanitizer does not reuse freed addresses, so
 * a slot per variable ever made has no bound. A known address is updated to what it is now. */
static int k408_cond_init(pthread_cond_t *cv, const pthread_condattr_t *a)
{
    clockid_t id = a && a == k408_attr ? k408_attr_clock : CLOCK_REALTIME;
    unsigned i = k408_slot(cv);
    if (i < k408_nconds || id != CLOCK_REALTIME) {
        assert(i < sizeof(k408_conds) / sizeof(k408_conds[0]));
        k408_conds[i].cv = cv;
        k408_conds[i].id = id;
        if (i == k408_nconds)
            k408_nconds++;
    }
    return pthread_cond_init(cv, a);
}

static long long k408_remaining_ms(pthread_cond_t *cv, const struct timespec *abs, long long step_ms)
{
    unsigned i = k408_slot(cv);
    clockid_t id = i < k408_nconds ? k408_conds[i].id : CLOCK_REALTIME;
    struct timespec now;
    clock_gettime(id, &now);
    return ((long long)abs->tv_sec - now.tv_sec) * 1000 + (abs->tv_nsec - now.tv_nsec) / 1000000 -
           (id == CLOCK_REALTIME ? step_ms : 0);
}
#endif
