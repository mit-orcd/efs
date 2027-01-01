"""Production pool_upload for worker slices that only submit inline jobs."""


def inline_upload(write, job='chunk_put_job'):
    start = 'static int pool_upload(struct chunk_put_job *'
    if start not in write:  # pre-parking worker mutants have no upload helper
        return ''
    a = write.index(start)
    upload = write[a:write.index('\n}', a) + 2].replace('chunk_put_job', job)
    # These fixtures do not create a park record. Fail on an accidental trip
    # through the pool-only path instead of simulating a successful admission.
    return '''
struct parked_put { int queued; };
#define efs_buf_drain_enter() abort()
#define efs_buf_drain_leave() abort()
#define dcache_put_now_budgeted(...) (abort(), EFS_ERR_IO)
#define put_win_marked(...) abort()
#define put_win_quota(...) abort()
#define reclaim_kick(...) abort()
''' + upload + '''
#undef efs_buf_drain_enter
#undef efs_buf_drain_leave
#undef dcache_put_now_budgeted
#undef put_win_marked
#undef put_win_quota
#undef reclaim_kick
'''
