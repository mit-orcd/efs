/* K637: what the rollup times and totals of a directory and of its ancestor are after one entry leaves it.
 * rollup_sub_under() rescans the children (recompute_times_up) before child_idx_del() takes the entry out.
 *
 * ./tests/test_k637_unlink_rollup          strict: every total and time must describe the entries that remain.
 * ./tests/test_k637_unlink_rollup totals   the gate's form while K637 is open: totals are required, wrong times
 *                                          are printed as KNOWN-RED.
 */
#include "efs/metadata.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#define EARLY 1000ull
#define LATE 4000000000ull
#define MID_LO 2000ull
#define MID_HI 3000000000ull

static int bad_totals, bad_times, strict = 1;
static const char *layout, *what;

static struct efs_inode get(struct efs_export *ex, efs_ino_t ino)
{
    struct efs_inode r;
    assert(efs_export_get_inode(ex, ino, &r) == 0);
    return r;
}

static void want(const char *who, const char *field, uint64_t got, uint64_t exp, int is_time)
{
    if (got == exp)
        return;
    if (is_time) bad_times++; else bad_totals++;
    printf("%s %s %s: %s %s = %llu, expected %llu\n", is_time && !strict ? "KNOWN-RED" : "FAIL",
           layout, what, who, field, (unsigned long long)got, (unsigned long long)exp);
}

static void file(struct efs_export *tab, efs_ino_t ino, efs_ino_t dir, const char *name,
                 uint64_t size, uint64_t lo, uint64_t hi)
{
    assert(efs_export_create_with_ino(tab, ino, dir, S_IFREG | 0644, 0, 0, name) == ino);
    assert(efs_export_set_size(tab, ino, size) == 0);
    assert(efs_export_set_atime(tab, ino, lo, 0) == 0);
    assert(efs_export_set_mtime(tab, ino, hi) == 0);
}

/* An inode number that lives on shard 1 of the 8-shard layout. */
static efs_ino_t on_shard(efs_ino_t from)
{
    while (efs_export_shard_of(from, 3) != 1)
        from++;
    return from;
}

enum how { UNLINK_GHOST, UNLINK_DROP, UNLINK_INO, MOVE_OUT, RENAME_OVER, LAST_ONE };
static const char *names[] = { "unlink-keep-ghost", "unlink-drop", "unlink-by-ino", "rename-out", "rename-over", "unlink-last" };

static void run(int sharded, enum how how)
{
    struct efs_export ex;
    efs_export_init(&ex, 1, "k637");
    struct efs_export *tab = &ex;
    layout = sharded ? "sharded" : "flat";
    what = names[how];
    if (sharded) {
        ex.root.shard_bits = 3;
        ex.root.shard_count = 8;
        tab = efs_export_table(&ex, 1);
        assert(tab);
    }
    efs_ino_t top = on_shard(100), dir = on_shard(top + 1), other = on_shard(dir + 1);
    efs_ino_t keep = on_shard(other + 1), gone = on_shard(keep + 1);
    assert(efs_export_create_with_ino(tab, top, EFS_ROOT_INO, S_IFDIR | 0755, 0, 0, "top") == top);
    assert(efs_export_create_with_ino(tab, dir, top, S_IFDIR | 0755, 0, 0, "dir") == dir);
    /* The other directory lies outside top, so a moved entry leaves top's tree too. */
    assert(efs_export_create_with_ino(tab, other, EFS_ROOT_INO, S_IFDIR | 0755, 0, 0, "other") == other);
    if (how != LAST_ONE)
        file(tab, keep, how == RENAME_OVER ? other : dir, "keep", 10, MID_LO, MID_HI);
    file(tab, gone, dir, "gone", 100, EARLY, LATE);
    struct efs_inode d = get(tab, dir);
    assert(d.imm_tmin == EARLY && d.imm_tmax == LATE);

    /* &ex takes the sharded branch the mount takes; efs_export_unlink is table-local. */
    switch (how) {
    case UNLINK_GHOST: case LAST_ONE: assert(efs_export_unlink_name_ex(&ex, dir, "gone", 1) == EFS_OK); break;
    case UNLINK_DROP: assert(efs_export_unlink_name_ex(&ex, dir, "gone", 0) == EFS_OK); break;
    case UNLINK_INO: assert(efs_export_unlink(tab, gone) == EFS_OK); break;
    case MOVE_OUT: assert(efs_export_rename_at(&ex, dir, "gone", other, "moved") == EFS_OK); break;
    case RENAME_OVER: assert(efs_export_rename_at(&ex, other, "keep", dir, "gone") == EFS_OK); break;
    }
    struct efs_inode x;
    if (how != RENAME_OVER)
        assert(efs_export_lookup(&ex, dir, "gone", &x) != 0);

    d = get(tab, dir);
    struct efs_inode t = get(tab, top);
    int left = how != LAST_ONE;
    uint64_t lo = left ? MID_LO : 0, hi = left ? MID_HI : 0;
    want("dir", "imm_files", d.imm_files, left, 0);
    want("dir", "tree_files", d.tree_files, left, 0);
    want("dir", "imm_bytes", d.imm_bytes, left ? 10 : 0, 0);
    want("dir", "tree_bytes", d.tree_bytes, left ? 10 : 0, 0);
    want("dir", "imm_tmin", d.imm_tmin, lo, 1);
    want("dir", "imm_tmax", d.imm_tmax, hi, 1);
    want("dir", "tree_tmin", d.tree_tmin, lo, 1);
    want("dir", "tree_tmax", d.tree_tmax, hi, 1);
    want("ancestor", "tree_files", t.tree_files, left, 0);
    want("ancestor", "tree_dirs", t.tree_dirs, 1, 0);
    want("ancestor", "tree_bytes", t.tree_bytes, left ? 10 : 0, 0);
    /* The ancestor's range also holds dir's own times, which lie between MID_LO and MID_HI. */
    if (left) {
        want("ancestor", "tree_tmin", t.tree_tmin, MID_LO, 1);
        want("ancestor", "tree_tmax", t.tree_tmax, MID_HI, 1);
    } else {
        want("ancestor", "tree_tmin_not_removed", t.tree_tmin != EARLY, 1, 1);
        want("ancestor", "tree_tmax_not_removed", t.tree_tmax != LATE, 1, 1);
    }
    efs_export_free(&ex);
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "totals"))
        strict = 0;
    for (int s = 0; s < 2; s++)
        for (int h = UNLINK_GHOST; h <= LAST_ONE; h++)
            run(s, (enum how)h);
    printf("k637 unlink rollup: %d wrong totals, %d wrong times\n", bad_totals, bad_times);
    return bad_totals || (strict && bad_times) ? 1 : 0;
}
