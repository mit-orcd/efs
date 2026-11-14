#ifndef EFS_TEST_READ_PROOF_WAIT_PROBE_H
#define EFS_TEST_READ_PROOF_WAIT_PROBE_H
/* Test binary only: compile the complete production translation units with
 * observable pthread waits. No owner fields or extracted function bodies. */
#include <pthread.h>
int read_proof_test_wait(pthread_cond_t *, pthread_mutex_t *);
int read_proof_test_timedwait(pthread_cond_t *, pthread_mutex_t *, const struct timespec *);
#define pthread_cond_wait read_proof_test_wait
#define pthread_cond_timedwait read_proof_test_timedwait
#endif
