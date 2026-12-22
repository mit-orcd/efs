/* K440: the open-retry worker's pause between passes, a condition wait so a stop ends it at once. K393: the
 * condition and its deadline are on CLOCK_MONOTONIC (as pending_create_slot_init in open.c), so a wall-clock
 * step back cannot lengthen one pause. macOS (unit tests only) has no condition clock: relative wait there. */
#ifndef EFS_OPEN_RETRY_WAIT_H
#define EFS_OPEN_RETRY_WAIT_H
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>

static inline void efs_open_retry_cv_init(pthread_cond_t *cv)
{
    pthread_condattr_t attr;
    int rc = pthread_condattr_init(&attr);
#ifndef __APPLE__
    if (!rc) rc = pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);
#endif
    if (!rc) rc = pthread_cond_init(cv, &attr);
    if (rc) abort(); /* on a realtime condition the deadline would read as past: fail closed */
    pthread_condattr_destroy(&attr);
}

/* Waits up to ms on cv unless *running is already 0; returns at once on a broadcast under mu. */
static inline void efs_open_retry_pause(pthread_mutex_t *mu, pthread_cond_t *cv, uint64_t ms, const int *running)
{
    struct timespec at;
#ifdef __APPLE__
    at.tv_sec = (time_t)(ms / 1000u); at.tv_nsec = (long)(ms % 1000u) * 1000000L;
#else
    clock_gettime(CLOCK_MONOTONIC, &at);
    at.tv_sec += (time_t)(ms / 1000u); at.tv_nsec += (long)(ms % 1000u) * 1000000L;
    if (at.tv_nsec >= 1000000000L) { at.tv_sec++; at.tv_nsec -= 1000000000L; }
#endif
    pthread_mutex_lock(mu);
    if (__atomic_load_n(running, __ATOMIC_ACQUIRE))
#ifdef __APPLE__
        (void)pthread_cond_timedwait_relative_np(cv, mu, &at);
#else
        (void)pthread_cond_timedwait(cv, mu, &at);
#endif
    pthread_mutex_unlock(mu);
}
#endif
