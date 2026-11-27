/* K183 measurement helper, LD_PRELOADed into efsd and efs-fuse; not product
 * code. Every 60 s appends glibc mallinfo2 (all arenas) to
 * $HEAPSTAT_DIR/<pid>.tsv, in bytes: in_use is malloc'd bytes in arenas,
 * mmapped is malloc'd bytes in their own mappings; their sum is the heap in
 * use. Direct mmap() calls are not counted.
 *
 *   gcc -O2 -shared -fPIC -o heapstat.so heapstat.c -lpthread
 */
#define _GNU_SOURCE
#include <errno.h>
#include <malloc.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void *run(void *dir)
{
    char path[4096];
    snprintf(path, sizeof(path), "%s/%d.tsv", (char *)dir, (int)getpid());
    FILE *f = fopen(path, "a");
    if (!f) {
        perror("heapstat");
        return NULL;
    }
    fprintf(f, "# %s\nepoch\tin_use\tmmapped\tarena\tfree\n", program_invocation_short_name);
    for (;;) {
        struct mallinfo2 m = mallinfo2();
        fprintf(f, "%lld\t%zu\t%zu\t%zu\t%zu\n", (long long)time(NULL), m.uordblks, m.hblkhd, m.arena,
                m.fordblks);
        fflush(f);
        sleep(60);
    }
}

__attribute__((constructor)) static void heapstat_start(void)
{
    const char *name = program_invocation_short_name;
    char *dir = getenv("HEAPSTAT_DIR");
    sigset_t all, old;
    pthread_t t;

    if (!dir || (strcmp(name, "efsd") && strcmp(name, "efs-fuse")))
        return;
    sigfillset(&all); /* the program's signal handling must not see this thread */
    pthread_sigmask(SIG_SETMASK, &all, &old);
    if (!pthread_create(&t, NULL, run, dir))
        pthread_detach(t);
    pthread_sigmask(SIG_SETMASK, &old, NULL);
}
