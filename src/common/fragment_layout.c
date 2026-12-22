#include "efs/fragment_layout.h"

#include <stddef.h>
#include <string.h>

static const char hex[] = "0123456789abcdef";

static void write_hex(char *text, unsigned digits, uint64_t value)
{
    while (digits != 0) {
        text[--digits] = hex[value & 15u];
        value >>= 4;
    }
}

static bool read_hex(const char *text, unsigned digits, uint64_t *value)
{
    uint64_t parsed = 0;
    for (unsigned i = 0; i < digits; ++i) {
        const char *digit = strchr(hex, text[i]);
        if (!digit || *digit == '\0')
            return false;
        parsed = (parsed << 4) | (uint64_t)(digit - hex);
    }
    *value = parsed;
    return true;
}

bool efs_fragment_name_encode(const struct efs_fragment_name *name,
                              char out[static EFS_FRAGMENT_NAME_CAPACITY])
{
    if (name->slot > 2 || name->generation == 0)
        return false;

    write_hex(out, 8, name->export_id);
    out[8] = '.';
    write_hex(out + 9, 16, name->inode);
    out[25] = '.';
    write_hex(out + 26, 8, name->chunk);
    out[34] = '.';
    out[35] = (char)('0' + name->slot);
    out[36] = '.';
    write_hex(out + 37, 16, name->generation);
    out[53] = '.';
    for (unsigned i = 0; i < EFS_FRAGMENT_CHECKSUM_BYTES; ++i)
        write_hex(out + 54 + 2 * i, 2, name->checksum[i]);
    out[EFS_FRAGMENT_NAME_BYTES] = '\0';
    return true;
}

bool efs_fragment_name_decode(const char *text, struct efs_fragment_name *out)
{
    struct efs_fragment_name name;
    uint64_t export_id, chunk, byte;

    if (strlen(text) != EFS_FRAGMENT_NAME_BYTES ||
        text[8] != '.' || text[25] != '.' || text[34] != '.' ||
        text[36] != '.' || text[53] != '.' ||
        text[35] < '0' || text[35] > '2' ||
        !read_hex(text, 8, &export_id) ||
        !read_hex(text + 9, 16, &name.inode) ||
        !read_hex(text + 26, 8, &chunk) ||
        !read_hex(text + 37, 16, &name.generation) || name.generation == 0)
        return false;

    name.export_id = (uint32_t)export_id;
    name.chunk = (uint32_t)chunk;
    name.slot = (uint8_t)(text[35] - '0');
    for (unsigned i = 0; i < EFS_FRAGMENT_CHECKSUM_BYTES; ++i) {
        if (!read_hex(text + 54 + 2 * i, 2, &byte))
            return false;
        name.checksum[i] = (uint8_t)byte;
    }
    *out = name;
    return true;
}

bool efs_fragment_split(uint32_t logical_length, struct efs_fragment_split *out)
{
    const uint32_t block_size = 4096u;
    const uint32_t max_fragment = 64u * 1024u;
    if (logical_length == 0 || logical_length > 2 * max_fragment)
        return false;

    uint32_t first = logical_length;
    if (logical_length > max_fragment)
        first = (logical_length + 1) / 2;
    uint32_t second = logical_length - first;

    *out = (struct efs_fragment_split) {
        .data_offset = {0, second ? first : 0},
        .data_length = {first, second},
        .stored_length = (first + block_size - 1) & ~(block_size - 1)
    };
    return true;
}
