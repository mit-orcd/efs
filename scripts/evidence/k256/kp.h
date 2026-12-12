/* K256 probe: per-thread counters, no shared writes on the measured path; each thread's table is printed to stderr
 * at exit as `KP <thread name> <stage> n sum_us 2ms-bins...`. Diagnostics only, never built into EFS. */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <sys/prctl.h>
#define KP_STAGES 12
#define KP_BINS 512
struct kp { char name[16]; uint64_t n[KP_STAGES], sum[KP_STAGES], bin[KP_STAGES][KP_BINS]; struct kp *next; };
static struct kp *kp_all;
static pthread_mutex_t kp_mu = PTHREAD_MUTEX_INITIALIZER;
static __thread struct kp *kp_me;
static const char *const kp_stage[KP_STAGES];
static uint64_t kp_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u;
}
static void kp_add(int s, uint64_t v)
{
    if (!kp_me) {
        if (!(kp_me = calloc(1, sizeof(*kp_me)))) return;
        prctl(PR_GET_NAME, kp_me->name);
        pthread_mutex_lock(&kp_mu);
        kp_me->next = kp_all;
        kp_all = kp_me;
        pthread_mutex_unlock(&kp_mu);
    }
    kp_me->n[s]++;
    kp_me->sum[s] += v;
    kp_me->bin[s][v / 2000 < KP_BINS ? v / 2000 : KP_BINS - 1]++;
}
__attribute__((destructor)) static void kp_dump(void)
{
    for (struct kp *k = kp_all; k; k = k->next)
        for (int s = 0; s < KP_STAGES; s++) {
            if (!k->n[s]) continue;
            fprintf(stderr, "KP %s %s %llu %llu", k->name, kp_stage[s],
                    (unsigned long long)k->n[s], (unsigned long long)k->sum[s]);
            for (int b = 0; b < KP_BINS; b++)
                if (k->bin[s][b]) fprintf(stderr, " %d:%llu", b * 2, (unsigned long long)k->bin[s][b]);
            fputc('\n', stderr);
        }
}
