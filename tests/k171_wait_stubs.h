/* Stand-ins for progress.h's retry-loop wait, for harnesses that slice an RPC
 * loop and keep their own clock (passed with -include). By default no scope: a
 * loop ends at the thread deadline alone, as the real functions do. A scope
 * case sets fake_scope: the loop then has no attempt cap and ends once
 * fake_stall looks have passed without progress. The clock rules themselves are
 * test_k171_progress.py's. */
/* A harness that includes progress.h passes it with -include before this file:
 * the macros below must not rewrite its declarations. */
#ifndef EFS_CLIENT_PROGRESS_H
struct efs_wait { int unused; };
struct efs_wait_scope { int unused; };
#define EFS_WAIT_B_MS 30000
#endif
#define FAKE static __attribute__((unused)) int
FAKE fake_scope; /* a data scope is installed */
FAKE fake_stall; /* in a scope: the look that finds B passed; 0 never */
FAKE fake_events, fake_moves, fake_marks;
static inline void fake_wait_done(struct efs_wait *w) { (void)w; }
/* A function, not a macro: gcc refuses the address of an object as a condition. */
static inline int *fake_current(void) { return fake_scope ? &fake_scope : (int *)0; }
static inline int fake_stalled(void)
{
    if (fake_stall > 1) { fake_stall--; return 0; }
    return fake_stall;
}
#define efs_wait_done fake_wait_done
#define efs_wait_begin(w) ((void)(w))
#define efs_wait_current() fake_current()
#define efs_client_rpc_bounded() (fake_scope || efs_client_rpc_deadline_ms() != 0)
#define efs_wait_over(w) ((void)(w), fake_scope ? fake_stalled() : efs_client_rpc_past_deadline())
#define efs_wait_event() ((void)fake_events++)
#define efs_wait_moved(w, at) ((void)(w), (void)(at), (void)fake_moves++)
#define efs_wait_operation_stalled(w) ((void)(w), (void)__atomic_fetch_add(&fake_marks,1,__ATOMIC_RELAXED))
/* A harness that includes progress.h may link the real progress.c: its scopes and ends stay real there. */
#ifndef EFS_CLIENT_PROGRESS_H
/* A loop's end as a time: the thread deadline alone, as without a scope. A harness with a clock redefines it. */
#define efs_wait_until(w, source) ((void)(w), (void)(source), efs_client_rpc_deadline_ms())
#define efs_wait_scope_enter(s, end) ((void)(s), (void)(end))
#define efs_wait_scope_leave(s) ((void)(s))
#endif
