"""Exercise STATUS capacity selection and formatting with controlled filesystem reports."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def section(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


def display():
    mgmt = (ROOT / 'src/mgmt/efs_mgmt.c').read_text()
    placement = (ROOT / 'src/common/placement.c').read_text()
    code = r'''
#include <stdio.h>
#include <assert.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include "efs/protocol.h"
static int blocks;
static int device(const char *path, struct stat *st) {
    (void)path;
    st->st_dev = 1;
    return 0;
}
static int sample(const char *path, struct statvfs *fs) {
    (void)path;
    if (blocks < 0) return -1;
    *fs = (struct statvfs){.f_frsize=4096, .f_blocks=blocks, .f_bavail=blocks/2 + (blocks > 0 ? (1280ul << 20) / 4096 : 0)}; /* + the guard reserve (K443) */;
    return 0;
}
#define stat(path,out) device(path,out)
#define statvfs(path,out) sample(path,out)
#include "efs/storage_capacity.h"
'''
    code += section(placement, 'static int cap_fits(', 'bool efs_is_local_node(')
    code += section(mgmt, 'static void format_bytes(', '/* Short STATUS probe')
    code += r'''
static void show(unsigned n, unsigned positive, int last, int down, uint64_t quota) {
    struct { unsigned node_count; } members = {n}, *list = &members;
    const char paths[1][EFS_MAX_PATH] = {"mock"};
    uint64_t cap_quota[EFS_MAX_NODES], cap_room[EFS_MAX_NODES];
    uint32_t ncap = 0;
    int all_have_capacity = 1, down_nodes = down, up_nodes = (int)n - down;
    for (unsigned i = 0; i < n; ++i) {
        int up = !down || i+1 != n;
        struct efs_msg_status_reply current = {0};
        current.quota = quota;
        current.used = 4096;
        blocks = i < positive ? 2 : last;
        current.capacity_valid = efs_storage_capacity(paths, 1, quota, current.used,
            &current.capacity_bytes, &current.available_bytes) == 0;
        if (!blocks) assert(current.capacity_valid && !current.capacity_bytes && !current.available_bytes);
'''
    code += section(mgmt, '        if (up && current.capacity_valid', '        if (up)\n            print_member_recovery')
    code += '    }\n'
    code += section(mgmt, '    if (all_have_capacity &&', '    const char *cluster_state')
    code += r'''
}
int main(void) {
    show(3, 2, 0, 0, 8192);
    show(4, 2, 0, 0, 0);
    show(4, 3, 0, 0, 0);
    show(3, 3, 0, 0, 0);
    show(3, 2, -1, 0, 8192);
    show(3, 3, 0, 0, 4096);
    show(3, 2, -1, 0, 0);
    show(3, 3, 0, 1, 0);
    show(2, 2, 0, 0, 0);
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / 'capacity'
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'include'),
                        '-x', 'c', '-', '-o', str(exe)], input=code, text=True, check=True)
        return subprocess.check_output([str(exe)], text=True).splitlines()


class Capacity(unittest.TestCase):
    def test_status(self):
        zero = ['Usable (2+1 logical): used=0 B  free=0 B  capacity=0 B (n/a; filesystem capacity)',
                'Usable bytes: used=0 free=0 capacity=0']
        positive = ['Usable (2+1 logical): used=8.00 KiB  free=8.00 KiB  capacity=16.00 KiB (50.0%; filesystem capacity)',
                    'Usable bytes: used=8192 free=8192 capacity=16384']
        full = ['Usable (2+1 logical): used=8.00 KiB  free=0 B  capacity=8.00 KiB (100.0%; filesystem capacity)',
                'Usable bytes: used=8192 free=0 capacity=8192']
        unknown = 'Usable (2+1 logical): n/a (storage capacity unavailable)'
        degraded = 'Usable (2+1 logical): degraded (2/3 nodes up)'
        self.assertEqual(display(), zero * 2 + positive * 3 + full + [unknown, degraded, unknown])


if __name__ == '__main__':
    unittest.main()
