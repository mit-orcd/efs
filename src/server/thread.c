#include "server_internal.h"

/* Conn/writer stacks: hello_ack is heap-allocated now, so 1 MiB is ample and
 * avoids ~8 GiB of VA when 512 conn threads are live. */
#define EFSD_THREAD_STACK (1 * 1024 * 1024)

static int thread_create(pthread_t *tid, int detach, void *(*fn)(void *), void *arg)
{
    pthread_attr_t attr;
    int rc = pthread_attr_init(&attr);
    if (rc != 0) /* a joinable thread can do without attributes; a detached one cannot */
        return detach ? rc : pthread_create(tid, NULL, fn, arg);
    /* A refused stack size leaves the default one. */
    (void)pthread_attr_setstacksize(&attr, EFSD_THREAD_STACK);
    if (detach)
        rc = pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    if (rc == 0)
        rc = pthread_create(tid, &attr, fn, arg);
    pthread_attr_destroy(&attr);
    return rc;
}

int efsd_pthread_create(pthread_t *tid, void *(*fn)(void *), void *arg)
{
    return thread_create(tid, 0, fn, arg);
}

int efsd_pthread_create_detached(void *(*fn)(void *), void *arg)
{
    pthread_t tid;
    return thread_create(&tid, 1, fn, arg);
}
