/* Authority substitute for focused FUSE function-extraction tests.
 * Model the FileID held for the operation and enforce balanced release. */
#ifndef EFS_TEST_DELEGATION_FIXTURE_H
#define EFS_TEST_DELEGATION_FIXTURE_H
#include "../src/client/efs_fuse/delegation.h"
#include <assert.h>

static unsigned fixture_barriers;
int efs_metadata_begin(struct efs_metadata_barrier *b, const struct efs_inode *row, int reading)
{
    (void)reading;
    assert(!fixture_barriers++);
    b->ino = row->ino;
    b->generation = row->generation;
    b->id.seq = 1;
    return EFS_OK;
}

int efs_metadata_end(struct efs_metadata_barrier *b)
{
    if (b->id.seq) {
        assert(fixture_barriers == 1);
        fixture_barriers--;
    }
    return EFS_OK;
}

/* No proof: the focused tests drive the long path. */
__attribute__((unused)) static int fixture_proved;
int efs_metadata_proved(const struct efs_inode *row) { (void)row; return fixture_proved; }
#endif
