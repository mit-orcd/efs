#ifndef EFS_CLIENT_PROGRESS_H
#define EFS_CLIENT_PROGRESS_H

#include <pthread.h>

#include "efs/common.h"

/* progress.c: waits that end on lack of progress, not on a total time (D64;
 * docs/status/2026-11/k171-close-flush-deadline-20261125.md section 14).
 *
 * A data entry point installs a wait scope; its operation then has one record
 * of the time of its last real event (a fragment acknowledged, a record
 * applied, a command answered, a release). A wait in a scope ends
 * EFS_WAIT_B_MS after the later of its start and the last event of what it
 * waits for. A waiter takes over the source's event TIME, never "now", so an
 * event passes up a chain of waiters unchanged and waiters in a cycle cannot
 * renew each other.
 *
 * Steps. A source inside a step that has its own bound, ending at or after the
 * waiter's expiry, keeps the waiter until the step is seen ended without
 * progress; at the latest B after the step's end (a step that overran). One
 * step end counts per event, and one more for a longer step that began before
 * the counted end: jobs of one record overlap, and a retry begun in that time
 * cannot be told from them.
 *
 * Progress and refusal. efs_wait_event and efs_step_progress are for results
 * that advance the operation. A refusal (BUSY, STALE, NOT_FOUND, a quota), an
 * error or a timeout is none: leave its step with efs_step_end and stamp
 * nothing, or a retry loop renews itself and its waiters for ever.
 *
 * When a waiter learns of progress. A record wakes the conditions watched on it
 * when its last event rises and when the end of its latest open step changes.
 * So whatever names a record for others to wait on holds an efs_watch of it
 * with the condition those waiters sleep on, from before they can read it until
 * before it can go; each member of a fixed set is watched that way. A woken
 * waiter looks, takes over what it sees and so wakes the watchers of its own
 * record: progress passes up a chain. Only a rise or a change wakes and a look
 * copies times, never "now", so a cycle cannot renew itself. A wake takes only
 * progress.c's own lock: events and steps may be made with any mutex held, the
 * waiter's included. A wait behind a record nothing watches sees it only when
 * its own sleep ends.
 *
 * The clock is monotonic. If it jumps past an expiry (a paused VM), every wait
 * behind a source that has stamped nothing since ends at its next look: a
 * pause cannot be told from silence, as with the client's deadlines today.
 *
 * Without a scope every function keeps the caller's behaviour of before: a
 * wait ends at the thread's RPC deadline, and never without one. The thread
 * deadline and the scope's absolute end clip every wait.
 *
 * Lifetime. A record lives in its outermost scope's frame. progress.c aborts
 * with a "progress-contract" line if a scope is left out of order or on
 * another thread, or with a qlock taken inside it still held, and if the
 * outermost one is left while another thread has joined the record, a step or
 * wait on it is open, or it is watched.
 *
 * Owner: progress.c alone writes struct efs_progress; the event and step times
 * are atomic, so a waiter may read another operation's record while that
 * operation, or the object that names it, is kept alive.
 */

#ifndef EFS_WAIT_B_MS
#define EFS_WAIT_B_MS EFS_IO_TIMEOUT_MS
#endif

struct efs_step {
    struct efs_step *next;
    struct efs_progress *rec; /* NULL: not open */
    uint64_t end_ms, bound_ms;
};

struct efs_sleeper;
struct efs_watch;

/* Zero one to use it as a merge target or a hand-over slot. */
struct efs_progress {
    uint64_t event_ms; /* monotonic ms of the last event; 0 none */
    uint64_t step_end_ms, step_bound_ms; /* the latest-ending open step */
    struct efs_step *steps;
    struct efs_watch *watches;
    struct efs_sleeper *sleeper; /* the owner's current one, for a canceller */
    unsigned joined; /* scopes other jobs have on this record */
    int cancelled;
};

struct efs_wait_scope {
    struct efs_progress own; /* used by the outermost scope only */
    struct efs_progress *rec;
    uint64_t absolute_ms; /* the caller's real end; 0 none */
    struct efs_wait_scope *prev;
    unsigned qlocks; /* held by the thread on entry */
    int joined, borrowed;
};

/* Install s. A nested scope reports into the same record and can only narrow
 * the absolute end. Leave in reverse order, on the same thread. */
void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t absolute_ms);
/* For a job another thread runs for an operation (a PUT on a pool worker): its
 * events and steps go to that operation's record. rec is what the submitter
 * got from efs_wait_record(), NULL if it had no scope (then nothing is
 * installed). The thread has no scope, or one on rec (the job run inline). The
 * submitter leaves its scope only after every such job has left. */
void efs_wait_scope_join(struct efs_wait_scope *s, struct efs_progress *rec,
                         uint64_t absolute_ms);
void efs_wait_scope_leave(struct efs_wait_scope *s);
struct efs_wait_scope *efs_wait_current(void);
struct efs_progress *efs_wait_record(void); /* NULL without a scope */
/* Is a client RPC of this thread bounded: a scope or a thread deadline? */
int efs_client_rpc_bounded(void);

/* The current operation advanced. No-op without a scope. */
void efs_wait_event(void);

/* The current operation enters a step that ends by itself within bound_ms. s
 * is the caller's, and every begin is followed by exactly one of the two ends.
 * Steps may nest and the jobs of one record may overlap: a waiter sees the one
 * that ends last. No-op without a scope. */
void efs_step_begin(struct efs_step *s, uint64_t bound_ms);
void efs_step_progress(struct efs_step *s); /* its result is progress */
void efs_step_end(struct efs_step *s);      /* it is not: see above */

/* A source for a wait on a fixed set (the PUT windows open at entry, queued
 * jobs): zero one struct efs_progress, merge each holder's record into it
 * under the mutex that keeps them alive, and wait on it. Each holder is watched
 * with the condition waited on. The same call hands a record over to an object
 * when its holder leaves, outside any step. */
void efs_progress_merge(struct efs_progress *into,
                        const struct efs_progress *from);

struct efs_wait {
    uint64_t since_ms;
    uint64_t seen_ms;       /* newest source event or movement */
    uint64_t step_used_ms;  /* the step end counted since that */
    int step_more;          /* the one further end has been counted */
    uint64_t step_bound_ms; /* its length, for the give-up log; 0 none */
    uint64_t cv_gen;        /* of the condition when this wait last returned */
    struct efs_step behind; /* the source's step, passed on to our waiters */
};

void efs_wait_begin(struct efs_wait *w);
/* The quantity this wait alone depends on moved at at_ms: its queue position,
 * a new best of what the head needs, a member of its fixed set leaving. Renews
 * this wait, never a record. Only movement toward a target fixed when the wait
 * began counts. */
void efs_wait_moved(struct efs_wait *w, uint64_t at_ms);
/* Monotonic ms at which the wait expires as things stand; 0 = never. source
 * is the record of what is waited for: NULL = only time passes; the current
 * operation's own record = a retry loop or a sleep of its own. */
uint64_t efs_wait_until(struct efs_wait *w, const struct efs_progress *source);

/* A condition these waits sleep on, woken with efs_cv_broadcast from any
 * thread, with or without a mutex held. A wait aborts on one that efs_cv_init
 * did not make. Nothing to destroy: it outlives its sleepers and watches. */
struct efs_cv {
    struct efs_sleeper *sleepers;
    uint64_t gen; /* wakes so far */
    unsigned made;
};
void efs_cv_init(struct efs_cv *c);
void efs_cv_broadcast(struct efs_cv *c);

/* While set, rec's progress wakes c. Zero one before its first set; the owner
 * serialises set and drop, and drops it before rec can go. */
struct efs_watch {
    struct efs_watch *next;
    struct efs_progress *rec; /* NULL: not set */
    struct efs_cv *cv;
};
void efs_watch_set(struct efs_watch *w, struct efs_progress *rec,
                   struct efs_cv *c);
void efs_watch_drop(struct efs_watch *w); /* no-op if not set */

/* One sleep of a "while (condition not met)" loop, with mu held: EFS_ERR_BUSY
 * when expired or cancelled, EFS_OK after a wake or at the expiry (re-check the
 * condition, then call again), EFS_ERR_IO if the wait fails. wake_ms (0 none)
 * bounds this one sleep earlier. The condition is always checked before the
 * expiry. One struct efs_wait sleeps on one condition. A call may return at once
 * (its first does), as after any wake. */
int efs_wait_cond(struct efs_wait *w, struct efs_cv *c, pthread_mutex_t *mu,
                  const struct efs_progress *source, uint64_t wake_ms);
/* Every wait that was begun and looked at is ended, whatever the outcome.
 * source is what the source had reached by now (NULL if none): its last event
 * is taken over before what the wait passed on is dropped. A source that has
 * gone is passed as the slot it handed its record to. */
void efs_wait_end(struct efs_wait *w, const struct efs_progress *source);

/* Any thread: the operation that owns rec is to stop waiting. Its current and
 * later efs_wait_cond calls return EFS_ERR_BUSY; jobs that joined the record
 * go on. The caller keeps rec alive across the call.
 * efs_wait_cancelled tells the owner why it woke. */
void efs_wait_cancel(struct efs_progress *rec);
int efs_wait_cancelled(void);

/* The clock. A test builds with EFS_WAIT_HOOKS and supplies it and the one
 * blocking call, a sleep on a condition progress.c made on that clock;
 * until_ms 0 = no limit. Returns 0, ETIMEDOUT or an error. */
uint64_t efs_wait_now_ms(void);
#ifdef EFS_WAIT_HOOKS
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until_ms);
#endif

/* The append lock: FIFO, and its waiters follow the holder's progress. A
 * release renews the waits queued at that moment and hands them the releaser's
 * last event. The thread that took it releases it. A wait that passes one
 * second prints "append-wait" once; giving up prints "append-wait-timeout". */
struct efs_qlock {
    pthread_mutex_t mu;
    struct efs_cv cv;
    struct efs_qlock_waiter *head, *tail;
    int held;
    pthread_t owner;
    struct efs_progress *holder; /* NULL: the holder has no scope */
    struct efs_watch watch;      /* of the holder, waking cv */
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
