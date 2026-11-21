#ifndef EFS_CLIENT_PUT_PHASE_H
#define EFS_CLIENT_PUT_PHASE_H
#include <stdint.h>
/* Instrumentation-only build plus explicit startup path. Normal builds erase
 * every timing call. Never enable by changing the normal build defaults. */
#ifndef EFS_PUT_PHASE_DIAGNOSTICS
#define EFS_PUT_PHASE_DIAGNOSTICS 0
#endif
enum efs_put_phase { EFS_PP_BODY, EFS_PP_ADMIT, EFS_PP_RUN, EFS_PP_ATTEMPT,
                     EFS_PP_PAUSE, EFS_PP_STRIPE, EFS_PP_COUNT };
struct efs_put_phase_token { uint64_t start; unsigned slot, phase, depth, active, clock_ok; };
#if EFS_PUT_PHASE_DIAGNOSTICS
int efs_put_phase_init(const char *path); /* startup only, before any workers */
struct efs_put_phase_token efs_put_phase_begin(unsigned phase);
void efs_put_phase_end(struct efs_put_phase_token token, int rc);
#else
static inline int efs_put_phase_init(const char *path) { (void)path; return 0; }
static inline struct efs_put_phase_token efs_put_phase_begin(unsigned phase)
{ (void)phase; return (struct efs_put_phase_token){0}; }
static inline void efs_put_phase_end(struct efs_put_phase_token token, int rc)
{ (void)token; (void)rc; }
#endif
/* GNU C expression: evaluate the original int-returning call exactly once,
 * including when it is an operand of a short-circuit condition. */
#if EFS_PUT_PHASE_DIAGNOSTICS
#define EFS_PUT_PHASE_VALUE(phase, expression) __extension__ ({ \
    struct efs_put_phase_token efs_pp_t = efs_put_phase_begin(phase); \
    int efs_pp_rc = (expression); efs_put_phase_end(efs_pp_t, efs_pp_rc); efs_pp_rc; })
#else
#define EFS_PUT_PHASE_VALUE(phase, expression) (expression)
#endif
#endif
