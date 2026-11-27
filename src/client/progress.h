#ifndef EFS_CLIENT_PROGRESS_H
#define EFS_CLIENT_PROGRESS_H

#include <pthread.h>

#include "efs/common.h"

/* progress.c: waits that end on lack of progress, not on a total time (D64;
 * docs/status/2026-11/k171-close-flush-deadline-20261125.md section 14).
 *
 * A data entry point installs a wait scope; its thread's operation then has
 * one record of the time of its last real event (a fragment acknowledged, a
 * record applied, a command answered, a release). A wait in a scope ends
 * EFS_WAIT_B_MS after the later of its start and the last event of what it
 * waits for. A waiter takes over the source's event TIME, never "now", so an
 * event passes up a chain of waiters unchanged and waiters in a cycle cannot
 * renew each other. A source inside a step that has its own bound keeps the
 * waiter until that bound, once per event.
 *
 * Without a scope every function keeps the caller's behaviour of before: a
 * wait ends at the thread's RPC deadline, and never without one. The thread
 * deadline and the scope's absolute end clip every wait.
 *
 * Owner: progress.c alone writes struct efs_progress; fields are read and
 *   written atomically, so a waiter may read a holder's record.
 * Lifetime: a record lives in its outermost scope's frame. A thread leaves a
 *   scope only after unlocking every efs_qlock it took inside it.
 */

#ifndef EFS_WAIT_B_MS
#define EFS_WAIT_B_MS EFS_IO_TIMEOUT_MS
#endif

struct efs_progress {
    uint64_t event_ms;    /* monotonic ms of the last event; 0 none */
    uint64_t step_end_ms; /* inside a step bounded to this time; 0 not */
    uint64_t step_bound_ms;
    uint64_t behind_end_ms; /* the step of what this operation waits for */
    uint64_t behind_bound_ms;
};

struct efs_wait_scope {
    struct efs_progress own; /* used by the outermost scope only */
    struct efs_progress *rec;
    uint64_t absolute_ms; /* the caller's real end; 0 none */
    struct efs_wait_scope *prev;
};

/* Install s. A nested scope reports into the same record and can only narrow
 * the absolute end. Leave in reverse order, on the same thread. */
void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t absolute_ms);
void efs_wait_scope_leave(struct efs_wait_scope *s);
struct efs_wait_scope *efs_wait_current(void);
/* Is a client RPC of this thread bounded: a scope or a thread deadline? */
int efs_client_rpc_bounded(void);

/* The current operation advanced. No-op without a scope. */
void efs_wait_event(void);

/* The current operation enters a step that ends by itself within bound_ms,
 * and leaves it with what begin returned; report the step's result with
 * efs_wait_event() before leaving, or a waiter past its own bound sees neither.
 * No-op without a scope. */
struct efs_step { uint64_t end_ms, bound_ms; };
struct efs_step efs_step_begin(uint64_t bound_ms);
void efs_step_end(struct efs_step previous);

struct efs_wait {
    uint64_t since_ms;
    uint64_t seen_ms;       /* newest source event taken over */
    uint64_t step_used_ms;  /* the one step end counted since that event */
    uint64_t step_bound_ms; /* its length, for the give-up log; 0 none */
};

void efs_wait_begin(struct efs_wait *w);
/* After a wait: clears what it passed up to this operation's own waiters. */
void efs_wait_end(void);
/* Monotonic ms at which the wait expires as things stand; 0 = never. source
 * is the record of what is waited for: NULL = only time passes; the current
 * operation's own record = a retry loop or a sleep of its own. */
uint64_t efs_wait_until(struct efs_wait *w, const struct efs_progress *source);
/* One sleep of a "while (condition not met)" loop, with mu held: EFS_ERR_BUSY
 * when expired, EFS_OK after a wake or at the expiry (re-check the condition,
 * then call again), EFS_ERR_IO if the wait fails. wake_ms (0 none) bounds this
 * one sleep earlier. The condition is always checked before the expiry. */
int efs_wait_cond(struct efs_wait *w, pthread_cond_t *cv, pthread_mutex_t *mu,
                  const struct efs_progress *source, uint64_t wake_ms);

/* The clock and the one blocking call; a test builds with EFS_WAIT_HOOKS and
 * supplies both. until_ms 0 = no limit. Returns 0, ETIMEDOUT or an error.
 * Every cv that reaches efs_wait_sleep or efs_wait_cond must come from
 * efs_wait_cond_init (monotonic): a PTHREAD_COND_INITIALIZER one does not. */
int efs_wait_cond_init(pthread_cond_t *cv);
uint64_t efs_wait_now_ms(void);
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until_ms);

/* The append lock: FIFO, and its waiters follow the holder's progress. A wait
 * that passes one second prints "append-wait" once; giving up prints
 * "append-wait-timeout". */
struct efs_qlock {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    struct efs_qlock_waiter *head, *tail;
    int held;
    uint64_t released_ms;       /* renews the waits queued behind */
    uint64_t released_event_ms; /* releasers' last real event; inherited */
    const struct efs_progress *holder; /* NULL: the holder has no scope */
    uint64_t holder_ino, held_since_ms;
    const char *holder_op;
};

int efs_qlock_init(struct efs_qlock *l);
/* EFS_OK with the lock held, or EFS_ERR_BUSY / EFS_ERR_IO without it. op is a
 * string constant naming the holder's operation. */
int efs_qlock_lock(struct efs_qlock *l, uint64_t ino, const char *op);
/* EFS_ERR_BUSY if held or if anyone is queued. */
int efs_qlock_trylock(struct efs_qlock *l, uint64_t ino, const char *op);
void efs_qlock_unlock(struct efs_qlock *l);

#endif
