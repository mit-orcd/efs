#include "efs/checksum.h"
#include "blake3.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void efs_hash(const void *data, size_t len, uint8_t out[EFS_HASH_SIZE])
{
    blake3_hasher hasher;
    blake3_hasher_init(&hasher);
    blake3_hasher_update(&hasher, data, len);
    blake3_hasher_finalize(&hasher, out, EFS_HASH_SIZE);
}

void efs_sum(const void *data, size_t len, uint8_t out[EFS_SUM_SIZE])
{
    blake3_hasher hasher;
    blake3_hasher_init(&hasher);
    blake3_hasher_update(&hasher, data, len);
    blake3_hasher_finalize(&hasher, out, EFS_SUM_SIZE);
}

static uint32_t crc_tab[8][256];
static pthread_once_t crc_once = PTHREAD_ONCE_INIT;

static void crc_init(void)
{
    uint32_t i, j, c;

    for (i = 0; i < 256; i++) {
        c = i;
        for (j = 0; j < 8; j++)
            c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
        crc_tab[0][i] = c;
    }
    for (i = 0; i < 256; i++) {
        c = crc_tab[0][i];
        for (j = 1; j < 8; j++) {
            c = crc_tab[0][c & 0xFF] ^ (c >> 8);
            crc_tab[j][i] = c;
        }
    }
}

uint32_t efs_crc32(const void *data, size_t len)
{
    const uint8_t *p = data;
    uint32_t c = 0xFFFFFFFFu;
    pthread_once(&crc_once, crc_init);
    /* Slicing by eight keeps the IEEE polynomial and initial/final XORs.
     * Explicit little-endian assembly is alignment- and endian-independent;
     * the x86 CRC32 instruction computes a different polynomial (CRC32C). */
    while (len >= 8) {
        c ^= (uint32_t)p[0] | (uint32_t)p[1] << 8 |
             (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
        c = crc_tab[7][c & 0xFF] ^ crc_tab[6][(c >> 8) & 0xFF] ^
            crc_tab[5][(c >> 16) & 0xFF] ^ crc_tab[4][c >> 24] ^
            crc_tab[3][p[4]] ^ crc_tab[2][p[5]] ^
            crc_tab[1][p[6]] ^ crc_tab[0][p[7]];
        p += 8;
        len -= 8;
    }
    while (len--)
        c = crc_tab[0][(c ^ *p++) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

/* pthread_once target for the cached 64 KiB zero-fragment digest. */
static uint8_t g_zero_frag_digest[EFS_SUM_SIZE];
static void efs_zero_frag_digest_init(void)
{
    static const uint8_t zeros[EFS_FRAGMENT_SIZE];
    efs_sum(zeros, EFS_FRAGMENT_SIZE, g_zero_frag_digest);
}

void efs_hash_zero_fragment_len(size_t frag_len, uint8_t out[EFS_SUM_SIZE])
{
    /* Cache default meta/data fragment size (64 KiB). pthread_once makes the
     * lazy init thread-safe (the previous racy `ready` flag could let two
     * threads hash simultaneously and one read a half-written digest). */
    static pthread_once_t once_default = PTHREAD_ONCE_INIT;
    if (frag_len == EFS_FRAGMENT_SIZE) {
        pthread_once(&once_default, efs_zero_frag_digest_init);
        memcpy(out, g_zero_frag_digest, EFS_SUM_SIZE);
        return;
    }
    if (frag_len == 0 || frag_len > EFS_MAX_FRAGMENT_SIZE) {
        memset(out, 0, EFS_SUM_SIZE);
        return;
    }
    uint8_t *zeros = calloc(1, frag_len);
    if (!zeros) {
        memset(out, 0, EFS_SUM_SIZE);
        return;
    }
    efs_sum(zeros, frag_len, out);
    free(zeros);
}

void efs_hash_zero_fragment(uint8_t out[EFS_SUM_SIZE])
{
    efs_hash_zero_fragment_len(EFS_FRAGMENT_SIZE, out);
}

int efs_bytes_are_zero(const void *data, size_t len)
{
    if (!data)
        return 0;
    if (len == 0)
        return 1;
    /* memcmp vs a BSS zero page is far faster than a hand-rolled word loop
     * (glibc uses AVX). Chunk/fragment sizes are the PUT/GET hot path. */
    static const uint8_t zero_frag[EFS_FRAGMENT_SIZE];
    static const uint8_t zero_chunk[EFS_DEFAULT_CHUNK_SIZE];
    if (len == EFS_FRAGMENT_SIZE)
        return memcmp(data, zero_frag, EFS_FRAGMENT_SIZE) == 0;
    if (len == EFS_DEFAULT_CHUNK_SIZE)
        return memcmp(data, zero_chunk, EFS_DEFAULT_CHUNK_SIZE) == 0;

    const uint8_t *p = data;
    while (len >= EFS_FRAGMENT_SIZE) {
        if (memcmp(p, zero_frag, EFS_FRAGMENT_SIZE) != 0)
            return 0;
        p += EFS_FRAGMENT_SIZE;
        len -= EFS_FRAGMENT_SIZE;
    }
    if (len > 0 && memcmp(p, zero_frag, len) != 0)
        return 0;
    return 1;
}
