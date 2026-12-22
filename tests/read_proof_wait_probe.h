#ifndef EFS_TEST_READ_PROOF_WAIT_PROBE_H
#define EFS_TEST_READ_PROOF_WAIT_PROBE_H
/* Test binary only: compile the complete production translation units with
 * observable pthread waits. No owner fields or extracted function bodies. */
#include <pthread.h>
int read_proof_test_wait(pthread_cond_t *, pthread_mutex_t *);
int read_proof_test_timedwait(pthread_cond_t *, pthread_mutex_t *, const struct timespec *);
#define pthread_cond_wait read_proof_test_wait
#ifndef __APPLE__
/* K408: the clock of each condition variable, for the stepped-wall-clock case. */
int read_proof_test_cond_init(pthread_cond_t *, const pthread_condattr_t *);
int read_proof_test_setclock(pthread_condattr_t *, clockid_t);
#define pthread_cond_init read_proof_test_cond_init
#define pthread_condattr_setclock read_proof_test_setclock
#endif
#define pthread_cond_timedwait read_proof_test_timedwait
#endif
