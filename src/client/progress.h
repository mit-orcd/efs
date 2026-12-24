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
 * Waits in series. After a wait in a queue (an efs_qlock, the cache room line)
 * the operation is stalled since its last advance in that wait (its record's
 * event or efs_wait_operation_moved), or the wait's start if none: a wait it
 * begins from then on starts there, not at "now", until a newer advance. So a
 * call behind a silent holder gives its own work what is left of one B, not
 * another (K171). Time outside queues never counts. One exception (K249): a
 * wait for the mark of a stored chunk whose uploader had no scope (the reclaim
 * thread, the background REPORT's flush: its window carries no record, so no
 * event) starts its B at its own begin, so a call in a stalled scope can wait
 * up to one more B in each such wait (the flush makes one per stored chunk and
 * fails at the first that runs out); between the record and the mark that
 * uploader sends nothing (put_window.h).
 *
 * Steps. A source inside a step that has its own bound, ending at or after the
 * waiter's expiry, keeps the waiter while it is in that step; at the latest B
 * after the step's end (a step that overran). One step end counts per event, and
 * one more for a longer step that began before the counted end and before the
 * source's last close without progress (efs_step_end): jobs of one record
 * overlap, and a step opened after that close is a retry. A step counts as ended
 * once every open step of the source began after it. So a waiter does not know
 * which step it counted: while an older one is open it stays, up to that one's
 * end and B; and when the longer step ends first, it goes back to the shorter.
 * Steps are ordered by a counter, not the clock.
 *
 * The longest wait on one source after its last event, or after the wait's
 * start if later ("seen"), with L the longest step bound the source uses and d the
 * time one wake of the sleeper, with the relock of its mutex, takes to reach its
 * look (the first one is due at seen + B):
 *   the first counted step is open at a look no later than that one, so it ends
 *   by seen + B + d + L;
 *   the further one began before that end, so it ends by seen + B + d + 2 L.
 * A source whose steps end within their bounds is given up on by
 * seen + B + 2 d + 2 L: a sleeper kept past seen + B looks again after a step
 * closes, a second d. One that overran holds for B more: seen + 2 B + 2 d + 2 L.
 * A source with no step ends the wait at seen + B + d. absolute and the thread
 * deadline clip all of these. A step begun in those d may be counted: a record
 * shows only its latest-ending step, which may hide an older one, begun before
 * seen + B and still open, so refusing it would give up beside that work.
 *
 * Progress and refusal. efs_wait_event and efs_step_progress are for results
 * that advance the operation. A refusal (BUSY, STALE, NOT_FOUND, a quota), an
 * error or a timeout is none: leave its step with efs_step_end and stamp
 * nothing, or a retry loop renews itself and its waiters for ever.
 * One exception (K176, ruled Nov 28): a PUT refused as over quota may stamp
 * when the member's reclaimed count is higher than in its refusals before it,
 * while it has been refusing: room being freed is progress toward the write.
 * Its first refusal and an unchanged count stamp nothing. Deletes that go on
 * while others refill the store keep such a wait alive; its caller needs an
 * end of its own: the PUT's is B after its own last acknowledgement, a wait
 * these stamps do not renew (write.c, put_fragments_parallel_run).
 *
 * When a waiter learns of progress. A record's changes are: its last event
 * rises; the end of its latest open step or the begin of its oldest one
 * changes; a close without progress. A change signals, among the sleepers on the
 * conditions watched on the record, those that must act on it:
 *   a relay, one that follows another record while its own is watched or joined:
 *   every change;
 *   one sleeping past its plain expiry (B after what it has seen), kept by a
 *   step: every change;
 *   any other that follows a record: a close without progress of a step that
 *   reaches its plain expiry. Its look counts that step, so the retry after it
 *   is not counted.
 * The rest read the record when their own time comes: a sleep never goes past
 * the plain expiry without a look there. Events and steps, however many, signal
 * nobody else. A broadcast of the
 * condition and a new watch with it wake all its sleepers. A new watch or a new
 * job on a record wakes that record's relays, which then pass on what they had
 * skipped; a look made before they ran sees the record as it was, so watch a
 * record from before it can be waited on.
 * So whatever names a record for others to wait on holds an efs_watch of it
 * with the condition those waiters sleep on, from before they can read it until
 * before it can go; each member of a fixed set is watched that way. A signalled
 * waiter looks, takes over what it sees and so wakes the watchers of its own
 * record: progress passes up a chain. Only a rise or a change wakes and a look
 * copies times, never "now", so a cycle cannot renew itself. A wake takes only
 * progress.c's own lock: events and steps may be made with any mutex held, the
 * waiter's included. A wait on a source that does not wake its condition
 * aborts: NULL, the operation's own record, a record watched with that
 * condition, or a set made for it.
 *
 * Cancellation. efs_wait_cond, efs_line_wait and efs_qlock_lock run with the
 * thread's cancellation disabled and restore the caller's state on return: a
 * pthread_cancel takes effect only after the wait has ended.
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
 * outermost one is left while another thread has joined the record or a step or
 * wait on it is open. If it is left while watched, a fault build or a unit test
 * aborts too; a product build logs the same prefix, unlinks every watch (a
 * later drop does nothing, watch.rec reads NULL) and continues. That leak stays
 * a bug: what the watch stood for (a slot, a window) is still taken, and a
 * reader that took watch.rec just before the unlink can still reach the record.
 *
 * A hand-over slot (efs_progress_hand_over) lives inside an object: drop every
 * watch of it before the object is freed. progress.c cannot see that happen.
 *
 * Owner: progress.c alone writes struct efs_progress; its times are atomic, so a
 * waiter may read another operation's record while that operation, or the object
 * that names it, is kept alive.
 */

#ifndef EFS_WAIT_B_MS
#define EFS_WAIT_B_MS EFS_IO_TIMEOUT_MS
#endif

struct efs_step {
    struct efs_step *next;
    struct efs_progress *rec; /* NULL: not open */
    uint64_t end_ms, bound_ms;
    uint64_t seq;   /* when it began, in the order of steps */
    uint64_t since; /* the oldest begin it stands for */
};

/* The last close without progress (efs_step_end) a record has seen: the step
 * that closed, so that a waiter that did not look while it was open can still
 * count it. */
struct efs_closed {
    uint64_t seq; /* the close's place in the order of steps; 0 none */
    uint64_t at;  /* monotonic ms */
    uint64_t end_ms, bound_ms, step_seq;
};

struct efs_cv;
struct efs_sleeper;
struct efs_watch;

/* Zero one to use it as a hand-over slot. */
struct efs_progress {
    uint64_t event_ms; /* monotonic ms of the last event; 0 none */
    uint64_t moved_ms, stalled_ms; /* see "Waits in series" */
    uint64_t step_end_ms, step_bound_ms; /* the latest-ending open step */
    uint64_t step_seq;   /* that step's place in the order of steps */
    uint64_t step_since; /* the oldest open step's; 0 none */
    struct efs_closed closed;
    struct efs_step *steps;
    struct efs_watch *watches;
    struct efs_sleeper *sleepers; /* of the threads whose own record this is */
    const struct efs_cv *set_cv; /* a set: the condition it is waited on with */
    int of_self; /* a set that holds the merger's own record */
    unsigned joined; /* scopes other jobs have on this record */
    int cancelled;
    int killable; /* the owning call has a SIGKILL watch now (efs_wait_killable) */
    int interrupted; /* efs_wait_interrupt: a signal reached the caller; by itself it cancels nothing */
    int (*ask)(int); /* efs_wait_cancel_ask */
    int ask_arg;
};

struct efs_wait_scope {
    struct efs_progress own; /* used by the outermost scope only */
    struct efs_progress *rec;
    uint64_t absolute_ms; /* the caller's real end; 0 none */
    struct efs_wait_scope *prev;
    unsigned qlocks; /* held by the thread on entry */
    int joined, borrowed;
    /* Set by a caller that took the scope only so that others can follow its
     * record: this thread's RPCs keep the bounds of a caller without one. */
    int follow_only;
};

/* Install s. A nested scope reports into the same record and can only narrow
 * the absolute end. Leave in reverse order, on the same thread. */
void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t absolute_ms);
/* The absolute end of this thread's scope, 0 with none: a retry pause is never longer than what is left of it. */
uint64_t efs_wait_scope_end_ms(void);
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
/* Is a client RPC of this thread bounded: a scope (not a follow_only one) or a
 * thread deadline? Such a retry loop has no attempt cap. */
int efs_client_rpc_bounded(void);

/* The current operation advanced. No-op without a scope. */
void efs_wait_event(void);
/* rec advanced: for a record that is not the thread's scope (a background REPORT's). */
void efs_progress_event(struct efs_progress *rec);

/* The current operation enters a step that ends by itself within bound_ms. s
 * is the caller's, and every begin is followed by exactly one of the two ends.
 * Steps may nest and the jobs of one record may overlap: a waiter sees the one
 * that ends last. No-op without a scope. */
void efs_step_begin(struct efs_step *s, uint64_t bound_ms);
void efs_step_progress(struct efs_step *s); /* its result is progress */
void efs_step_end(struct efs_step *s);      /* it is not: see above */

/* A source for a wait on a fixed set (the PUT windows open at entry, queued
 * jobs): make it with efs_progress_set for the condition waited on, then merge
 * each member's record into it under the mutex that keeps them alive. Each
 * member must be watched with that condition. A set may stay empty. The step of
 * a set that holds the merger's own record is not passed on to it: it would read
 * as an open step of its own after the real one closed. */
void efs_progress_set(struct efs_progress *set, const struct efs_cv *c);
void efs_progress_merge(struct efs_progress *set,
                        const struct efs_progress *from, const struct efs_cv *c);
/* A holder leaves its record's last event to an object (a zeroed struct
 * efs_progress inside it), outside any step. Waiters on the slot need a watch of
 * it, as of any record. */
void efs_progress_hand_over(struct efs_progress *slot,
                            const struct efs_progress *from);

struct efs_wait {
    uint64_t since_ms;      /* when it began */
    uint64_t from_ms;       /* where its B starts: since_ms, or the stall's */
    uint64_t seen_ms;       /* newest source event or movement */
    uint64_t step_used_ms;  /* the step end counted since that */
    uint64_t step_used_seq; /* that step's place in the order of steps */
    int step_more;          /* the one further end has been counted */
    uint64_t step_bound_ms; /* its length, for the give-up log; 0 none */
    uint64_t cv_gen;        /* of the condition when this wait last returned */
    uint64_t plain_ms;      /* B after seen: the expiry no step has extended */
    struct efs_step behind; /* the source's step, passed on to our waiters */
};

void efs_wait_begin(struct efs_wait *w);
/* Is the retry loop that began w over? Past the thread deadline; in a scope
 * (not a follow_only one) also at the scope's end, or B after the later of w's
 * begin and the operation's last event. Never without either. A reply that has
 * arrived is judged by the thread deadline alone. */
int efs_wait_over(struct efs_wait *w);
/* For __attribute__((cleanup)): efs_wait_end(w, NULL). */
void efs_wait_done(struct efs_wait *w);
/* The quantity this wait alone depends on moved at at_ms: its queue position,
 * a new best of what the head needs, a member of its fixed set leaving. Renews
 * this wait, never a record. Only movement toward a target fixed when the wait
 * began counts. */
void efs_wait_moved(struct efs_wait *w, uint64_t at_ms);
/* Movement the current operation as a whole benefits from, though no event of
 * its own: the cache room it queues for came nearer. Success only: a release
 * or a job gone after a failure is none. */
void efs_wait_operation_moved(uint64_t at_ms);
/* w was spent in a queue: see "Waits in series". */
void efs_wait_operation_stalled(const struct efs_wait *w);
/* Monotonic ms at which the wait expires as things stand; 0 = never. source is
 * NULL (only time passes) or the current operation's own record (a retry loop or
 * a sleep of its own). Another record is looked at by efs_wait_cond only. */
uint64_t efs_wait_until(struct efs_wait *w, const struct efs_progress *source);

/* A condition these waits sleep on, woken with efs_cv_broadcast from any
 * thread, with or without a mutex held. A wait aborts on one that efs_cv_init
 * did not make. Nothing to destroy: it outlives its sleepers and watches. */
struct efs_cv {
    struct efs_sleeper *sleepers;
    uint64_t gen; /* wakes so far */
    unsigned made;
};
#define EFS_CV_MADE 0x45465343u
#define EFS_CV_INIT { NULL, 1, EFS_CV_MADE } /* a static one; gen as made */
void efs_cv_init(struct efs_cv *c);
void efs_cv_broadcast(struct efs_cv *c);

/* While set, rec's progress wakes c. Zero one before its first set; the owner
 * serialises set and drop, and drops it before rec can go. */
struct efs_watch {
    struct efs_watch *next;
    struct efs_progress *rec; /* NULL: not set */
    struct efs_cv *cv;
    int passing; /* of one sleep on its own record: no watch for anyone else */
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

/* Any thread: the operation that owns rec is to stop waiting. On the owner's
 * threads efs_wait_cond returns EFS_ERR_BUSY from then on and every wait looked
 * at is over; jobs that joined the record go on, and an exchange in flight is
 * not cut. A loop that pauses without a wait asks itself. The caller keeps rec
 * alive across the call.
 * efs_wait_cancelled tells the owner why it woke; efs_progress_cancelled asks
 * about a record on any thread, one that joined it included.
 *
 * A cancel that cannot be decided when it is first heard of leaves a question,
 * once per record: until rec is cancelled, every efs_progress_cancelled(rec),
 * so each look of the owner and each loop's own check on any thread, calls
 * ask(arg), and a nonzero answer cancels rec. Nothing wakes a sleep to ask: it
 * asks at its next look. ask runs on the looking thread, with the mutexes that
 * thread holds, never with progress.c's own lock. */
void efs_wait_cancel(struct efs_progress *rec);
void efs_wait_cancel_ask(struct efs_progress *rec, int (*ask)(int), int arg);
int efs_wait_cancelled(void);
int efs_progress_cancelled(struct efs_progress *rec);
/* Any thread: note that the caller was signalled. A wait that could last for as long as others keep it going asks
 * efs_wait_interrupted and cancels itself. */
void efs_wait_interrupt(struct efs_progress *rec);
int efs_wait_interrupted(void);

/* The calling operation's waits can be ended by a kill from now on (on), or no longer (0). Only such a call's
 * append-lock wait follows the file (efs_file_stored): a wait others can prolong must be killable. */
void efs_wait_killable(int on);
/* Any thread: data of ino was stored now: a fragment PUT acknowledged, or a REPORT record applied. Nothing else:
 * not a send, a lookup, a retry or a refusal. */
void efs_file_stored(efs_ino_t ino);

/* The clock. A test builds with EFS_WAIT_HOOKS and supplies it and the one
 * blocking call, a sleep on a condition progress.c made on that clock;
 * until_ms 0 = no limit. Returns 0, ETIMEDOUT or an error. */
uint64_t efs_wait_now_ms(void);

/* K465: the end of the FUSE request this thread serves, one no-progress budget from the handler's entry, shared by its
 * metadata calls; 0 outside a request. Not a deadline: a D64 wait or a lock does not read it. Scoped: the leave
 * restores what the enter found. */
struct efs_request_end { uint64_t prev, began; };
void efs_request_end_enter(struct efs_request_end *r);
void efs_request_end_leave(struct efs_request_end *r);
void efs_request_end_renew(void); /* a metadata call of the request completed: that is progress (D64) */
uint64_t efs_request_end_ms(void);
uint64_t efs_request_long_count(void); /* requests that lasted a budget or more: only these can the end have ended */
#ifdef EFS_WAIT_HOOKS
int efs_wait_sleep(pthread_cond_t *cv, pthread_mutex_t *mu, uint64_t until_ms);
/* efs_wait_until on any record, for the test's pinned times. */
uint64_t efs_wait_look(struct efs_wait *w, const struct efs_progress *source);
#endif

/* The line for a bounded pool: first come, first served, and nobody overtakes.
 * mu is the pool's mutex, held around every call here.
 *
 * Whatever may have made room calls efs_line_wake: only the head can use it, so
 * it alone is signalled; a head that leaves signals the next. A caller that
 * takes its room calls efs_line_served before it releases mu; one that ends
 * without taking it, whatever efs_line_wait answered, does not.
 *
 * In a scope a queued caller gives up B after the latest of its start, the last
 * time a caller ahead of it was served, and the progress of the work that will
 * make the room: it follows the records of the jobs in the pool's workers
 * (efs_line_busy), by the rules of every source, so an event of such a job
 * renews it, a step of one keeps it, and a refusal does neither. */
struct efs_line_waiter;
struct efs_line {
    struct efs_line_waiter *head, *tail;
    struct efs_cv cv;
    struct efs_watch *work; /* one per worker: the record of its job */
    unsigned nwork;
};
/* work: nwork zeroed watches that live as long as the line. */
#define EFS_LINE_INIT(work_, nwork_) \
    { NULL, NULL, EFS_CV_INIT, (work_), (nwork_) }
/* EFS_OK: ready(arg) holds and nobody is ahead; the caller takes its room
 * before it releases mu. EFS_ERR_BUSY: gave up, at B or the thread deadline, or
 * at end_ms (0 none; the clock of efs_wait_now_ms). EFS_ERR_IO: the sleep
 * failed. ready also says yes when the pool is stopping; the caller checks.
 * ready answers 1, 0, or -1: not yet, but what the head needs is nearer than
 * ever in this wait, which renews it. Only a new best toward a target fixed
 * when the wait began answers -1, so the renewals end. */
int efs_line_wait(struct efs_line *l, pthread_mutex_t *mu,
                  int (*ready)(const void *arg), const void *arg,
                  uint64_t end_ms);
void efs_line_served(struct efs_line *l);
void efs_line_wake(struct efs_line *l);
/* worker has taken a job of record rec (NULL: of no scope), in the mutex hold
 * that took it from the queue and wakes the line. efs_line_idle comes before
 * the job's completion can be seen: rec may go right after. */
void efs_line_busy(struct efs_line *l, unsigned worker,
                   struct efs_progress *rec);
void efs_line_idle(struct efs_line *l, unsigned worker);

/* The append lock and the writeback inode lock: FIFO, and waiters follow the
 * holder's progress (the holder's scope or joined scope). A release renews the waits queued at that moment and hands them the releaser's
 * last event. The thread that took it releases it. A wait that passes one
 * second prints "append-wait" once; giving up prints "append-wait-timeout". */
struct efs_qlock {
    pthread_mutex_t mu;
    struct efs_cv cv;
    struct efs_qlock_waiter *head, *tail;
    int held;
    int per_file; /* one inode's lock (the append lock), not a stripe: waiters follow efs_file_stored */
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
