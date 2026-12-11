/* K343 reproducer: every access to `counter` holds `mu`, one side is a pthread
 * TSD destructor that runs at thread exit. ThreadSanitizer is expected to report
 * a race (destructor without its lock set); tests/tsan.supp suppresses it. */
#include <pthread.h>
#include <stdio.h>
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_key_t key;
static long counter;
static void credit_destroy(void *p)
{
    (void)p;
    pthread_mutex_lock(&mu);
    counter -= 1;
    pthread_mutex_unlock(&mu);
}
static void *worker(void *arg)
{
    pthread_mutex_lock(&mu);
    counter += 1;
    pthread_mutex_unlock(&mu);
    pthread_setspecific(key, arg);
    return arg;
}
int main(void)
{
    pthread_t t[4];
    static char token;
    pthread_key_create(&key, credit_destroy);
    for (int round = 0; round < 200; round++) {
        for (int i = 0; i < 4; i++) pthread_create(&t[i], 0, worker, &token);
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
