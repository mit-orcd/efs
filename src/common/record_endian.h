/* Private byte codecs for fragment and packed-record formats.
 * Byte accesses permit unaligned buffers and do not depend on host endian. */
#ifndef EFS_RECORD_ENDIAN_H
#define EFS_RECORD_ENDIAN_H
#include <stdint.h>

static inline void efs_record_put_be16(uint8_t *p, uint16_t v)
{
    for (unsigned i = 2; i; ) { p[--i] = (uint8_t)v; v >>= 8; }
}
static inline uint16_t efs_record_get_be16(const uint8_t *p)
{
    uint16_t v = 0;
    for (unsigned i = 0; i < 2; i++) v = (uint16_t)((v << 8) | p[i]);
    return v;
}

static inline void efs_record_put_be32(uint8_t *p, uint32_t v)
{
    for (unsigned i = 4; i; ) { p[--i] = (uint8_t)v; v >>= 8; }
}
static inline uint32_t efs_record_get_be32(const uint8_t *p)
{
    uint32_t v = 0;
    for (unsigned i = 0; i < 4; i++) v = (uint32_t)((v << 8) | p[i]);
    return v;
}

static inline void efs_record_put_be64(uint8_t *p, uint64_t v)
{
    for (unsigned i = 8; i; ) { p[--i] = (uint8_t)v; v >>= 8; }
}
static inline uint64_t efs_record_get_be64(const uint8_t *p)
{
    uint64_t v = 0;
    for (unsigned i = 0; i < 8; i++) v = (uint64_t)((v << 8) | p[i]);
    return v;
}

#endif
