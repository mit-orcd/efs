#ifndef EFS_SERVER_APPEND_QUEUE_H
#define EFS_SERVER_APPEND_QUEUE_H
#include "efs/common.h"
#include <pthread.h>
#include <time.h>
#include <stdint.h>

/* K142: the ordered wait of appenders that find another mount's OPEN
 * reservation on a shared file. One FIFO per inode, kept in the memory of the
 * process that executes the appends (the covering leader); nothing here is
 * replicated, logged or persisted. An entry is a client uuid (a mount), not an
 * identity: every probe takes a fresh seq. Entries are ordered by arrival.
 * A holder's lease is its last-heard stamp: an entry not refreshed within
 * EFS_AQ_LEASE_MS (a waiter polls at least every 64 ms) is dropped, so a mount
 * that died, was fenced or gave up never blocks the entries behind it. The
 * table is bounded; when it is full a join fails and the caller serves the
 * request unordered (today's behaviour): host_append_gate then lets it through.
 * Time is CLOCK_MONOTONIC in ms, sampled inside the queue's mutex (a wall-clock
 * step or a stale reading made outside the lock must never expire live entries);
 * `clock` replaces it in tests. The lease must stay above ten of the client's
 * longest poll gaps (its backoff caps at 64 ms, append.c).
 * Design and arguments: docs/status/2026-11/k142-ordered-wait-20261119.md. */
#define EFS_AQ_MAX 256u
#define EFS_AQ_LEASE_MS 1000u
#define EFS_AQ_UUID 16u

enum { EFS_AQ_NONE = 0, /* nobody waits on the inode */
       EFS_AQ_HEAD,     /* the caller is the oldest waiter */
       EFS_AQ_BEHIND,   /* the caller waits, someone is ahead */
       EFS_AQ_ABSENT }; /* others wait, the caller is not queued */

struct efs_aq_entry {
    efs_ino_t ino;
    uint8_t uuid[EFS_AQ_UUID];
    uint64_t arrival, last_ms;
    int used;
};
struct efs_aq {
    pthread_mutex_t mu;
    struct efs_aq_entry e[EFS_AQ_MAX];
    unsigned n;
    uint64_t next;
    uint64_t (*clock)(void); /* tests only; NULL = CLOCK_MONOTONIC in ms */
};
#define EFS_AQ_INIT { .mu = PTHREAD_MUTEX_INITIALIZER }

/* The caller's place among the live entries of `ino` (expired ones are
 * dropped first). Does not refresh anything. */
int efs_aq_state(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid);
/* Append the caller at the tail, or refresh its stamp when it is queued.
 * 0, or -1 when the table is full (the caller is not queued). */
int efs_aq_join(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid);
/* Remove the caller's entry (its reserve was granted). */
void efs_aq_leave(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid);
/* Live entries of `ino`, in order, for tests and logs; returns the count. */
unsigned efs_aq_len(struct efs_aq *q, efs_ino_t ino);
#endif
