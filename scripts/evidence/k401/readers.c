/* K401 trace: the readers whose FUSE READs are counted. Usage: readers MODE FILE BLOCK [THREADS]
 * seq: one thread, read() of BLOCK until EOF. mt: THREADS threads on one descriptor, each pread()s the next
 * unclaimed block. mmap: MAP_PRIVATE, one thread touches every page in order. */
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static int fd;
static size_t block, size;
static uint64_t next, total;

static void *take(void *arg)
{
    char *buf = malloc(block);
    (void)arg;
    assert(buf);
    for (;;) {
        uint64_t off = __atomic_fetch_add(&next, block, __ATOMIC_RELAXED);
        ssize_t n = off < size ? pread(fd, buf, block, off) : 0;
        assert(n >= 0);
        if (!n)
            break;
        __atomic_add_fetch(&total, n, __ATOMIC_RELAXED);
    }
    free(buf);
    return NULL;
}

int main(int argc, char **argv)
{
    struct stat st;
    assert(argc >= 4);
    fd = open(argv[2], O_RDONLY);
    assert(fd >= 0 && !fstat(fd, &st));
    size = st.st_size;
    block = strtoul(argv[3], NULL, 0);
    if (!strcmp(argv[1], "seq")) {
        char *buf = malloc(block);
        ssize_t n;
        while ((n = read(fd, buf, block)) > 0)
            total += n;
        assert(!n);
    } else if (!strcmp(argv[1], "mt")) {
        pthread_t t[64];
        int k = argc > 4 ? atoi(argv[4]) : 8;
        assert(k > 0 && k <= 64);
        for (int i = 0; i < k; i++)
            assert(!pthread_create(&t[i], NULL, take, NULL));
        for (int i = 0; i < k; i++)
            pthread_join(t[i], NULL);
    } else {
        volatile char *m = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
        assert(m != MAP_FAILED);
        for (size_t o = 0; o < size; o += 4096)
            (void)m[o];
        total = size;
    }
    printf("%s block=%zu read=%llu\n", argv[1], block, (unsigned long long)total);
    return total == size ? 0 : 1;
}
