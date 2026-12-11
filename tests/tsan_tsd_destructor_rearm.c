/* K343 variant: credit_destroy's key has the lowest index; a chain of three
 * other destructors re-arms the next key each glibc round, so credit_destroy
 * runs in the last (4th) round, after libtsan's own thread finish. */
#include <pthread.h>
#include <stdio.h>
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_key_t key, k1, k2, k3;
static long counter;
static char token;
static void credit_destroy(void *p)
{
    (void)p;
    pthread_mutex_lock(&mu);
    counter -= 1;
    pthread_mutex_unlock(&mu);
}
static void d1(void *p) { pthread_setspecific(key, p); }
static void d2(void *p) { pthread_setspecific(k1, p); }
static void d3(void *p) { pthread_setspecific(k2, p); }
static void *worker(void *arg)
{
    pthread_mutex_lock(&mu);
    counter += 1;
    pthread_mutex_unlock(&mu);
    pthread_setspecific(k3, arg);
    return arg;
}
int main(void)
{
    pthread_t t[4];
    pthread_key_create(&key, credit_destroy);
    pthread_key_create(&k1, d1);
    pthread_key_create(&k2, d2);
    pthread_key_create(&k3, d3);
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
