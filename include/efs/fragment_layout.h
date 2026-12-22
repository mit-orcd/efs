#ifndef EFS_FRAGMENT_LAYOUT_H
#define EFS_FRAGMENT_LAYOUT_H

#include <stdbool.h>
#include <stdint.h>

#define EFS_FRAGMENT_NAME_BYTES 70u
#define EFS_FRAGMENT_NAME_CAPACITY (EFS_FRAGMENT_NAME_BYTES + 1u)
#define EFS_FRAGMENT_CHECKSUM_BYTES 8u

struct efs_fragment_name {
    uint32_t export_id;
    uint64_t inode;
    uint32_t chunk;
    uint8_t slot;
    uint64_t generation;
    uint8_t checksum[EFS_FRAGMENT_CHECKSUM_BYTES];
};

/* Logical ranges within the chunk image, before zero padding. A zero
 * length in slot 1 means structural absence. Content omission is external.
 * The last fragment's logical length comes from metadata; stored_length is padded. */
struct efs_fragment_split {
    uint32_t data_offset[2];
    uint32_t data_length[2];
    uint32_t stored_length;
};

bool efs_fragment_name_encode(const struct efs_fragment_name *name,
                              char out[static EFS_FRAGMENT_NAME_CAPACITY]);
bool efs_fragment_name_decode(const char *text, struct efs_fragment_name *out);
bool efs_fragment_split(uint32_t logical_length, struct efs_fragment_split *out);

#endif
