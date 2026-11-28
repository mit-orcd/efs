/* Evidence only: make gcc 14's libtsan as blind to pthread_cond_clockwait as gcc 11's, by forwarding the call
 * straight to libc past the interceptor. Build without -fsanitize; LD_PRELOAD into a TSan binary. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

int pthread_cond_clockwait(pthread_cond_t *c, pthread_mutex_t *m, clockid_t k, const struct timespec *t)
{
    static int (*real)(pthread_cond_t *, pthread_mutex_t *, clockid_t, const struct timespec *);
    static int said;
    if (!real) {
        void *libc = dlopen("libc.so.6", RTLD_LAZY | RTLD_NOLOAD);
        *(void **)&real = libc ? dlsym(libc, "pthread_cond_clockwait") : NULL;
        if (!real) abort();
    }
    if (!__atomic_exchange_n(&said, 1, __ATOMIC_RELAXED) && write(2, "shim: clockwait hidden\n", 23) < 0) abort();
    return real(c, m, k, t);
}
