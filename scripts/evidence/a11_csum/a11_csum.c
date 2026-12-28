#define _POSIX_C_SOURCE 200809L
#include "efs/checksum.h"
#include "blake3_impl.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static uint64_t now_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        perror("clock_gettime");
        exit(EXIT_FAILURE);
    }
    return (uint64_t)ts.tv_sec * 1000000000 + (uint64_t)ts.tv_nsec;
}

int main(int argc, char **argv)
{
    enum { copies = 64, max_bytes = 1024 * 1024 };
    const size_t sizes[] = {4096, 16384, EFS_FRAGMENT_SIZE, max_bytes};
    const size_t lanes = blake3_simd_degree();
    if (argc != 2 || lanes != strtoul(argv[1], NULL, 10)) {
        fprintf(stderr, "unexpected BLAKE3 SIMD degree: %zu\n", lanes);
        return EXIT_FAILURE;
    }
    printf("BLAKE3 runtime SIMD degree=%zu\n", lanes);
    uint8_t *data = malloc(copies * max_bytes);
    if (!data)
        return EXIT_FAILURE;

    uint32_t state = 1;
    for (size_t i = 0; i < copies * max_bytes; ++i) {
        state = state * 1664525u + 1013904223u;
        data[i] = state >> 24;
    }
    puts("bytes copies iterations ns/fragment ns/byte digest_guard");
    for (size_t size = 0; size < sizeof(sizes) / sizeof(sizes[0]); ++size) {
        const size_t bytes = sizes[size];
        const size_t iterations = bytes > EFS_FRAGMENT_SIZE ? 1024 : 16384;
        uint8_t sum[EFS_SUM_SIZE];
        uint32_t guard = 0;
        for (size_t i = 0; i < copies; ++i)
            efs_sum(data + i * bytes, bytes, sum);
        const uint64_t start = now_ns();
        for (size_t i = 0; i < iterations; ++i) {
            efs_sum(data + (i % copies) * bytes, bytes, sum);
            guard = guard * 33u + sum[i % EFS_SUM_SIZE];
        }
        const double ns = (double)(now_ns() - start) / iterations;
        printf("%zu %d %zu %.2f %.6f %08" PRIx32 "\n",
               bytes, copies, iterations, ns, ns / bytes, guard);
    }
    free(data);
    return EXIT_SUCCESS;
}
