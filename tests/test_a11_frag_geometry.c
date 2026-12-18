/* Standalone oracle for the ordinary codec. Logical offsets are mapped by
 * the test here. The mounted companion exercises the real offset mapping. */
#include "efs/erasure.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(expr) do { \
    if (!(expr)) { \
        fprintf(stderr, "length=%zu offset=%zu: %s failed (line %d)\n", \
                length, offset, #expr, __LINE__); \
        exit(1); \
    } \
} while (0)

static void round_trip(size_t length, size_t offset)
{
    const size_t chunk = EFS_DEFAULT_CHUNK_SIZE;
    uint8_t *image = calloc(1, chunk);
    uint8_t *decoded = malloc(chunk);
    uint8_t *parts[3] = {malloc(chunk / 2), malloc(chunk / 2), malloc(chunk / 2)};
    uint8_t *missing_buffer = malloc(chunk / 2);
    CHECK(image && decoded && parts[0] && parts[1] && parts[2] && missing_buffer);

    for (size_t done = 0; done < length;) {
        size_t within = (offset + done) % chunk;
        size_t count = chunk - within;
        if (count > length - done)
            count = length - done;
        memset(image, 0, chunk);
        for (size_t i = 0; i < count; ++i)
            image[within + i] = (uint8_t)(1 + ((done + i) * 71 % 251));
        CHECK(efs_encode_chunk(image, within + count, chunk, parts) == EFS_OK);

        for (int missing = 0; missing < 3; ++missing) {
            uint8_t *pair[3] = {parts[0], parts[1], parts[2]};
            memset(missing_buffer, 0xa5, chunk / 2);
            pair[missing] = missing_buffer;
            memset(decoded, 0xa5, chunk);
            CHECK(efs_decode_chunk(pair, chunk, (missing + 1) % 3,
                                   (missing + 2) % 3, missing,
                                   decoded, within + count) == EFS_OK);
            CHECK(memcmp(decoded, image, chunk) == 0);
        }
        done += count;
    }
    free(missing_buffer);
    for (int i = 0; i < 3; ++i)
        free(parts[i]);
    free(decoded);
    free(image);
}

int main(void)
{
    const size_t lengths[] = {1, 4095, 4096, 4097, 16 * 1024, 23 * 1024,
                              113 * 1024, 1024 * 1024};
    const size_t offsets[] = {0, 37, EFS_DEFAULT_CHUNK_SIZE - 17,
                              EFS_DEFAULT_CHUNK_SIZE + 37};
    for (size_t i = 0; i < sizeof(lengths) / sizeof(lengths[0]); ++i)
        for (size_t j = 0; j < sizeof(offsets) / sizeof(offsets[0]); ++j)
            round_trip(lengths[i], offsets[j]);
    puts("PASS: 32 length/offset cases, all three fragment pairs per chunk");
    return 0;
}
