/* statrate THREADS SECONDS same|diff PATH...: stat() calls per second, all threads together.
 * same: every thread stats PATH[0]; diff: thread i stats PATH[i % npaths]. */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static const char **paths; static int npaths, same, secs; static volatile int go = 1;
static unsigned long long total; static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;

static void *run(void *arg)
{
    const char *p = paths[same ? 0 : (long)arg % npaths];
    unsigned long long n = 0; struct stat st;
    while (go) { if (stat(p, &st)) { perror(p); exit(1); } n++; }
    pthread_mutex_lock(&mu); total += n; pthread_mutex_unlock(&mu);
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc < 5) return 2;
    int t = atoi(argv[1]); secs = atoi(argv[2]); same = !strcmp(argv[3], "same");
    paths = (const char **)argv + 4; npaths = argc - 4;
    pthread_t th[256]; if (t < 1 || t > 256) return 2;
    for (long i = 0; i < t; i++) pthread_create(&th[i], NULL, run, (void *)i);
    sleep(secs); go = 0;
    for (int i = 0; i < t; i++) pthread_join(th[i], NULL);
    printf("stat_per_s=%.0f\n", (double)total / secs);
    return 0;
}
