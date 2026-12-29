/* Stand-ins for progress.h's retry-loop wait, for harnesses that slice an RPC
 * loop and keep their own clock (passed with -include). By default no scope: a
 * loop ends at the thread deadline alone, as the real functions do. A scope
 * case sets fake_scope: the loop then has no attempt cap and ends once
 * fake_stall looks have passed without progress. The clock rules themselves are
 * test_k171_progress.py's. */
/* A harness that includes progress.h passes it with -include before this file:
 * the macros below must not rewrite its declarations. */
#include <stdint.h>
#ifndef EFS_CLIENT_PROGRESS_H
struct efs_wait { int unused; };
struct efs_wait_scope { int unused; };
#define EFS_WAIT_B_MS 30000
#endif
#define FAKE static __attribute__((unused)) int
FAKE fake_scope; /* a data scope is installed */
FAKE fake_stall; /* in a scope: the look that finds B passed; 0 never */
FAKE fake_events, fake_moves, fake_marks;
static __attribute__((unused)) uint64_t fake_end; /* K465: the end of a scope a loop entered itself */
/* A harness whose loops must reach that end redefines this with its own clock. */
#define fake_end_passed() 0
#define efs_request_end_ms() ((uint64_t)0) /* K465: no FUSE request in these harnesses */
#define efs_request_end_renew() ((void)0)
#define efs_wait_cancelled() 0 /* K518: no kill in these harnesses (opid_begin checks it) */
#define efs_wait_interrupted() 0
#ifndef EFS_CLIENT_PROGRESS_H
#define efs_wait_scope_end_ms() fake_end
#endif
static inline void fake_wait_done(struct efs_wait *w) { (void)w; }
/* A function, not a macro: gcc refuses the address of an object as a condition. */
static inline int *fake_current(void) { return fake_scope ? &fake_scope : (int *)0; }
static inline int fake_stalled(void)
{
    if (fake_stall > 1) { fake_stall--; return 0; }
    return fake_stall;
}
#define efs_wait_done fake_wait_done
#define efs_wait_begin(w) ((void)(*(w) = (struct efs_wait){0})) /* the real efs_wait_end reads it (K561 gate) */
#define efs_wait_current() fake_current()
#define efs_client_rpc_bounded() (fake_scope || efs_client_rpc_deadline_ms() != 0)
#define efs_wait_over(w) ((void)(w), fake_scope ? fake_stalled() : efs_client_rpc_past_deadline() || fake_end_passed())
#define efs_wait_event() ((void)fake_events++)
#define efs_wait_moved(w, at) ((void)(w), (void)(at), (void)fake_moves++)
#define efs_wait_operation_stalled(w) ((void)(w), (void)__atomic_fetch_add(&fake_marks,1,__ATOMIC_RELAXED))
/* A harness that includes progress.h may link the real progress.c: its scopes and ends stay real there. */
#ifndef EFS_CLIENT_PROGRESS_H
/* A loop's end as a time: the thread deadline alone, as without a scope. A harness with a clock redefines it. */
#define efs_wait_until(w, source) ((void)(w), (void)(source), efs_client_rpc_deadline_ms())
/* Functions, not macros: the RPC loops leave their own scope through __attribute__((cleanup)). */
static __attribute__((unused)) void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t end) { (void)s; if (end) fake_end = end; }
static __attribute__((unused)) void efs_wait_scope_leave(struct efs_wait_scope *s) { (void)s; fake_end = 0; }
#endif
