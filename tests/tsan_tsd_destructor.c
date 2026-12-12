/* K343 reproducer: every access to `counter` holds `mu`. A worker blocks in read() and is
 * cancelled (libfuse stops a worker this way); its TSD destructor then runs from the forced
 * unwind inside the intercepted read(), where ThreadSanitizer ignores the destructor's mutex
 * calls, so it reports a race on the locked `counter`. tests/tsan.supp suppresses it. */
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_key_t key;
static long counter;
static int fds[2];
static void credit_destroy(void *p)
{
    (void)p;
    pthread_mutex_lock(&mu);
    counter -= 1;
    pthread_mutex_unlock(&mu);
}
static void *worker(void *arg)
{
    char c;
    pthread_mutex_lock(&mu);
    counter += 1;
    pthread_mutex_unlock(&mu);
    pthread_setspecific(key, arg);
    for (;;)
        if (read(fds[0], &c, 1) < 0) break; /* cancelled here */
    return arg;
}
int main(void)
{
    pthread_t t[4];
    static char token;
    pipe(fds);
    pthread_key_create(&key, credit_destroy);
    for (int round = 0; round < 50; round++) {
        for (int i = 0; i < 4; i++) pthread_create(&t[i], 0, worker, &token);
        usleep(2000);
        for (int i = 0; i < 4; i++) pthread_cancel(t[i]);
        for (int i = 0; i < 100; i++) {
            pthread_mutex_lock(&mu);
            counter += 1;
            counter -= 1;
            pthread_mutex_unlock(&mu);
        }
        for (int i = 0; i < 4; i++) pthread_join(t[i], 0);
    }
    printf("counter %ld\n", counter);
    return counter ? 1 : 0;
}
