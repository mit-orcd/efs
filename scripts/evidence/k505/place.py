#!/usr/bin/env python3
"""K505: how many new fragments pick_write_path() puts off the drive a read guesses first (hash % n).

Slices the real pick_write_path(), path_spread_hash() and efs_ino_lock_slot() from a commit (default
b761dd85ab60) and feeds them new files of one chunk: one 64 KiB fragment a file on this member, inode numbers
of one directory (steps of 4096). "line" adds: take the hash's own drive if it is among the candidates.
"16 behind": drive 0 always has 16 writes in flight. No concurrency, no other queues. Three member ids;
each figure is the lowest and highest of the three. Run: place.py [commit]
"""
import pathlib
import re
import subprocess
import sys
import tempfile

REV = sys.argv[1] if len(sys.argv) > 1 else "b761dd85ab60"
ROOT = pathlib.Path(__file__).resolve().parents[3]


def cut(path, head):
    text = subprocess.check_output(["git", "-C", ROOT, "show", f"{REV}:{path}"], text=True)
    start = text.index(head)
    return text[start:text.index("\n}\n", start) + 3]


pick = cut("src/server/writer.c", "static uint32_t pick_write_path(")
old = "    return cand[path_spread_hash("
assert pick.count(old) == 1
line = pick.replace("pick_write_path(", "pick_with_line(").replace(
    old,
    "    uint32_t home = path_spread_hash(job->s, job->ino, job->chunk_index, job->fragment_index) % n;\n"
    "    for (uint32_t i = 0; i < nc; i++)\n        if (cand[i] == home)\n            return home;\n" + old)

C = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define EFS_MAX_STORAGE_PATHS 24
typedef uint64_t efs_ino_t;
struct efsd_server { uint32_t id; };
struct writer_job { struct efsd_server *s; efs_ino_t ino; uint32_t chunk_index, fragment_index; };
static struct { int npaths, inflight[24]; uint64_t assigned_bytes[24]; } g_pool;
''' + cut("include/efs/common.h", "static inline uint32_t efs_ino_lock_slot(") \
    + cut("src/server/server_internal.h", "static inline uint32_t path_spread_hash(") + pick + line + r'''
int main(void)
{
    static const int gib[] = { 1, 4, 16, 64 };
    printf("| drives | queue | form | GiB a drive | off hash, all so far %% | off hash, since the row above %% | fullest - emptiest drive MiB | worst on the way MiB |\n");
    printf("|---|---|---|---|---|---|---|---|\n");
    for (int n = 4; n <= 14; n += 10)
    for (int behind = 0; behind < 2; behind++)
    for (int form = 0; form < 2; form++) {
        double r[4][4][2];
        for (int id = 1; id <= 3; id++) {
            struct efsd_server s = { (uint32_t)id };
            memset(&g_pool, 0, sizeof(g_pool));
            g_pool.npaths = n;
            g_pool.inflight[0] = behind ? 16 : 0;
            uint64_t files = 0, off = 0, prevf = 0, prevo = 0, worst = 0;
            for (int c = 0; c < 4; c++) {
                double last = 0;
                for (uint64_t end = (uint64_t)gib[c] * 16384 * n; files < end; files++) {
                    struct writer_job j = { &s, 4096 * (files + 1) + 7, 0, (uint32_t)(files % 3) };
                    uint32_t p = form ? pick_with_line(&j, -1, 0) : pick_write_path(&j, -1, 0);
                    off += p != path_spread_hash(&s, j.ino, 0, j.fragment_index) % (uint32_t)n;
                    g_pool.assigned_bytes[p] += 65536;
                    if (files % 1024 == 1023 || files + 1 == end) {
                        uint64_t lo = UINT64_MAX, hi = 0;
                        for (int i = 0; i < n; i++) {
                            uint64_t b = g_pool.assigned_bytes[i];
                            lo = b < lo ? b : lo;
                            hi = b > hi ? b : hi;
                        }
                        worst = hi - lo > worst ? hi - lo : worst;
                        if (files + 1 == end)
                            last = (double)(hi - lo) / 1048576;
                    }
                }
                double v[4] = { 100.0 * off / files, 100.0 * (off - prevo) / (files - prevf), last,
                                (double)worst / 1048576 };
                prevf = files;
                prevo = off;
                for (int k = 0; k < 4; k++) {
                    if (id == 1 || v[k] < r[c][k][0]) r[c][k][0] = v[k];
                    if (id == 1 || v[k] > r[c][k][1]) r[c][k][1] = v[k];
                }
            }
        }
        for (int c = 0; c < 4; c++) {
            printf("| %d | %s | %s | %d ", n, behind ? "drive 0 16 behind" : "none", form ? "line" : "as is", gib[c]);
            for (int k = 0; k < 4; k++)
                printf(k < 2 ? "| %.3f to %.3f " : "| %.1f to %.1f ", r[c][k][0], r[c][k][1]);
            printf("|\n");
        }
    }
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    src = pathlib.Path(d, "place.c")
    src.write_text(C)
    subprocess.run(["cc", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-o", f"{d}/place", src], check=True)
    subprocess.run([f"{d}/place"], check=True)
