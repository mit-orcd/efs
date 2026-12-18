/* K393 clock piece, writer admission: slot_handoff's 5 s wait must be an elapsed wait. The fake
 * condition-variable wait converts the deadline it is given into the wait it would be, on the clock
 * the variable was initialized with, and the wall clock is stepped after the product has sampled
 * its deadline. A deadline built from CLOCK_REALTIME on a REALTIME variable lasts about the size of
 * the step; a monotonic variable and deadline do not move. Linux only: the fix needs
 * pthread_condattr_setclock (NOTRUN on macOS, never a pass). */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <time.h>
#include <pthread.h>
#include <unistd.h>
#ifdef __APPLE__
int main(void){puts("NOTRUN: Linux only (pthread_condattr_setclock)");return 77;}
#else
static long long rt_step_ms;            /* wall-clock step applied to CLOCK_REALTIME only */
static int step_after_sample, sampled;  /* step once, right after the first REALTIME sample */
static long long step_to_apply_ms;
static int k_clock_gettime(clockid_t id, struct timespec *ts)
{
    int rc = clock_gettime(id, ts);
    if (id == CLOCK_REALTIME) {
        ts->tv_sec += rt_step_ms / 1000;
        if (step_after_sample && !sampled) { sampled = 1; rt_step_ms += step_to_apply_ms; }
    }
    return rc;
}
/* clock of each condition variable, learned from its init attribute */
static struct { pthread_cond_t *cv; clockid_t id; } conds[64]; static int nconds;
static struct { pthread_condattr_t *a; clockid_t id; } attrs[8]; static int nattrs;
__attribute__((unused)) static int k_setclock(pthread_condattr_t *a, clockid_t id)
{ attrs[nattrs].a = a; attrs[nattrs].id = id; nattrs++; return pthread_condattr_setclock(a, id); }
static int k_cond_init(pthread_cond_t *cv, const pthread_condattr_t *a)
{
    clockid_t id = CLOCK_REALTIME;
    for (int i = nattrs - 1; a && i >= 0; i--) if (attrs[i].a == a) { id = attrs[i].id; break; }
    conds[nconds].cv = cv; conds[nconds].id = id; nconds++;
    return pthread_cond_init(cv, a);
}
static long long last_wait_ms = -1; static int waits;
static int k_timedwait(pthread_cond_t *cv, pthread_mutex_t *mu, const struct timespec *abs)
{
    clockid_t id = CLOCK_REALTIME;
    for (int i = nconds - 1; i >= 0; i--) if (conds[i].cv == cv) { id = conds[i].id; break; }
    struct timespec now; k_clock_gettime(id, &now);
    last_wait_ms = ((long long)abs->tv_sec - now.tv_sec) * 1000 + (abs->tv_nsec - now.tv_nsec) / 1000000;
    waits++; (void)mu; return ETIMEDOUT;
}
#define clock_gettime k_clock_gettime
#define pthread_cond_timedwait k_timedwait
#define pthread_cond_init k_cond_init
#define pthread_condattr_setclock k_setclock
#include "../src/server/writer.c"
#undef clock_gettime
#undef pthread_cond_timedwait
#undef pthread_cond_init
#undef pthread_condattr_setclock
__thread uint64_t efs_tls_chunk_gen, efs_tls_retire_mark;
int efsd_pthread_create(pthread_t *tid, void *(*fn)(void *), void *arg){return pthread_create(tid,NULL,fn,arg);}
uint64_t efs_iostats_now_us(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000+t.tv_nsec/1000;}
uint64_t efs_iostats_measure_us(void){return 0;}
void efs_iostats_add(int c,uint64_t b,uint64_t u,int e){(void)c;(void)b;(void)u;(void)e;}
void efs_hash_zero_fragment_len(size_t l,uint8_t o[EFS_SUM_SIZE]){(void)l;memset(o,0,EFS_SUM_SIZE);}
int server_find_fragment_root(struct efsd_server *s,struct efs_export *e,efs_ino_t i,uint32_t c,uint32_t f){(void)s;(void)e;(void)i;(void)c;(void)f;return -1;}
int server_write_fragment_with_sum_sync(struct efsd_server *s,struct efs_export *e,efs_ino_t i,uint32_t c,uint32_t f,const uint8_t *d,uint32_t l,const uint8_t k[EFS_SUM_SIZE]){(void)s;(void)e;(void)i;(void)c;(void)f;(void)d;(void)l;(void)k;return EFS_OK;}
int server_write_fragment_sync(struct efsd_server *s,struct efs_export *e,efs_ino_t i,uint32_t c,uint32_t f,const uint8_t *d,uint32_t l){(void)s;(void)e;(void)i;(void)c;(void)f;(void)d;(void)l;return EFS_OK;}

/* one admission wait with every slot occupied; returns the elapsed wait the fake computed */
static long long admission_wait_ms(long long step_ms)
{
    memset(&g_pool, 0, sizeof(g_pool));
    __atomic_store_n(&g_pool.running, 1, __ATOMIC_RELEASE);
    g_slots[0].state = WSLOT_QUEUED;         /* occupied: the job takes the fallback wait */
    rt_step_ms = 0; sampled = 0; step_after_sample = step_ms != 0; step_to_apply_ms = step_ms;
    waits = 0; last_wait_ms = -1;
    struct writer_job job; memset(&job, 0, sizeof(job));
    int queued = 0;
    int rc = slot_handoff(&job, 1, &queued);
    assert(rc == EFS_ERR_BUSY && waits == 1 && !queued);
    return last_wait_ms;
}
int main(void)
{
    long long plain = admission_wait_ms(0);
    fprintf(stderr, "K393 clock (writer): wait without a step %lld ms\n", plain);
    assert(plain > 4900 && plain <= 5000);
    long long back = admission_wait_ms(-600 * 1000LL);
    fprintf(stderr, "K393 clock (writer): wait after the wall clock stepped back 600 s %lld ms\n", back);
    assert(back > 4900 && back <= 5000 && "a backward wall-clock step lengthened the 5 s admission wait");
    long long fwd = admission_wait_ms(600 * 1000LL);
    fprintf(stderr, "K393 clock (writer): wait after the wall clock stepped forward 600 s %lld ms\n", fwd);
    assert(fwd > 4900 && fwd <= 5000 && "a forward wall-clock step ended the 5 s admission wait at once");
    puts("K393 clock (writer): the 5 s admission wait does not move with the wall clock PASS");
    return 0;
}
#endif
