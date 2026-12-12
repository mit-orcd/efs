#!/usr/bin/env python3
"""K159: the retry block of the production efs_fuse_lookup_at (lookup.c): an armed pid's LOOKUP of a regular file
takes the OPEN lease with an internal O_RDONLY open, re-looks-up while the file is gone (bounded by K159_TRIES),
stops without a pin on any other answer, repeats the parent-row checks of the first pass on every re-lookup,
and does nothing for an unarmed pid or a non-regular file. Behavioural: every branch is driven, not read."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]; s = csrc.module('efs_fuse')
def fn(name):
    m = re.search(r'^(?:static )?[^\n;]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    return s[m.start():s.index('\n}', m.end()) + 2]
tries = re.search(r'#define K159_TRIES (\d+)', s).group(1)
code = r'''
#include <efs/metadata.h>
#include "delegation_fixture.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
typedef uint64_t fuse_ino_t;
struct fuse_entry_param {uint64_t ino;};
struct fuse_file_info {int flags; uint64_t fh;};
struct fuse_ctx {pid_t pid;};
static struct {uint64_t export_id;} g_client = {1};
#define FUSE_ROOT_ID 1
#define EFS_STATS_NAME ".stats"
#define EFS_FIND_NAME ".find"
#define K159_TRIES ''' + tries + r'''
static unsigned k159_armed_n = 1;
static int walked;
static void k159_walked(pid_t p) { (void)p; walked++; }
static void *t_req = (void *)1;
static int armed = 1, rpcs, opens, pins, last_pin_ino, open_rc[16], open_n, rpc_rc[16], rpc_mode[16], rpc_parent[16], dir_x_rc[16], dir_x_n;
static struct fuse_ctx *fuse_req_ctx(void *r) { static struct fuse_ctx c = {77}; (void)r; return &c; }
static int k159_is_armed(pid_t p) { (void)p; return armed; }
static void k159_pin_put(fuse_ino_t n, pid_t p, const struct fuse_file_info *fi) { (void)p; assert(fi->flags == O_RDONLY); pins++; last_pin_ino = (int)n; }
static int efs_fuse_open_ino(fuse_ino_t n, struct fuse_file_info *fi) { (void)n; assert(fi->flags == O_RDONLY); int r = open_rc[open_n < 15 ? open_n : 15]; open_n++; opens++; return r; }
static fuse_ino_t virt_parent(fuse_ino_t n) { return n; }
static fuse_ino_t vq_intern(fuse_ino_t n, const char *s, uint64_t v, size_t l) { (void)s; (void)v; (void)l; return n; }
static void vq_unreserve(fuse_ino_t n) { (void)n; }
static uint64_t virtual_version(const char *s, size_t l) { (void)s; (void)l; return 0; }
static int virtual_access(fuse_ino_t n) { (void)n; return 0; }
static int find_res_intern(fuse_ino_t n, const char *s, const char *name, fuse_ino_t *q) { (void)n; (void)s; (void)name; (void)q; return EFS_ERR_NOT_FOUND; }
static int command_script(const char *s) { (void)s; return 0; }
static const char efs_command_source[] = "test";
static fuse_ino_t virt_commands_ino(fuse_ino_t n) { return n; }
static fuse_ino_t virt_find_ino(fuse_ino_t n) { return n; }
static int virt_kind(fuse_ino_t n) { (void)n; return 0; }
static int commands_enabled(void) { return 0; }
static int check_dir_x(struct efs_inode *n) { (void)n; int r = dir_x_rc[dir_x_n < 15 ? dir_x_n : 15]; dir_x_n++; return r; }
static int efs_client_rpc_lookup_parent(uint64_t x, efs_ino_t p, const char *n, struct efs_inode *out, struct efs_inode *parent)
{ (void)x; (void)n; if (!fixture_barriers) rpcs++; int i = rpcs <= 16 ? rpcs-1 : 15; memset(parent, 0, sizeof(*parent)); parent->ino = rpc_parent[i] ? (efs_ino_t)rpc_parent[i] : p; parent->mode = S_IFDIR | 0755;
  memset(out, 0, sizeof(*out)); out->ino = 100 + (efs_ino_t)rpcs; out->mode = rpc_mode[i] ? (mode_t)rpc_mode[i] : (S_IFREG | 0644); return rpc_rc[i]; }
static void efs_client_lookup_note(const struct efs_inode *r) { (void)r; }
static void efs_client_adopt_lookup(struct efs_inode *a, struct efs_inode *b) { (void)a; (void)b; }
static void fill_entry_row(fuse_ino_t n, struct fuse_entry_param *e, struct efs_inode *r) { (void)r; e->ino = n; }
static int fuse_stat_errno_create(int rc, const char *w, efs_ino_t p, const char *n) { (void)w; (void)p; (void)n; return rc ? -EIO : 0; }
int efs_metadata_interrupted(void) { return 0; }
static int lookup_fill(fuse_ino_t n, struct fuse_entry_param *e, void *p) { (void)p; e->ino = n; return 0; }
static int efs_client_stat_refresh(efs_ino_t n, struct efs_inode *o) { memset(o, 0, sizeof(*o)); o->ino = n; return 0; }
''' + fn('fuse_stat_errno') + fn('lookup_regular_barrier')+fn('efs_fuse_lookup_at') + r'''
static void reset(void) { memset(open_rc, 0, sizeof open_rc); memset(rpc_rc, 0, sizeof rpc_rc); memset(rpc_mode, 0, sizeof rpc_mode);
  memset(rpc_parent, 0, sizeof rpc_parent); memset(dir_x_rc, 0, sizeof dir_x_rc); rpcs = opens = pins = open_n = dir_x_n = walked = 0; last_pin_ino = 0; armed = 1; }
int main(void)
{
    struct fuse_entry_param e;
    reset(); assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == 1 && rpcs == 1 && pins == 1 && last_pin_ino == 101 && walked == 0);   /* held at once */
    reset(); open_rc[0] = open_rc[1] = -ESTALE; assert(efs_fuse_lookup_at(7, "f", &e) == 0);
    assert(opens == 3 && rpcs == 3 && pins == 1 && last_pin_ino == 103 && e.ino == 103);        /* re-looks-up while gone; pins the last */
    reset(); open_rc[0] = -EBUSY; open_rc[1] = -EAGAIN; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == 3 && pins == 1);
    reset(); for (int i = 0; i < 15; i++) open_rc[i] = -ESTALE;
    assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == K159_TRIES && pins == 0 && walked == 1);              /* bounded, no pin, still answers */
    reset(); open_rc[0] = -EACCES; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == 1 && rpcs == 1 && pins == 0);  /* refused: no loop */
    reset(); open_rc[0] = -ESTALE; rpc_rc[1] = EFS_ERR_NET; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && e.ino == 101 && pins == 0 && opens == 1 && walked == 1);  /* N2: the LOOKUP that succeeded is not undone */
    reset(); open_rc[0] = -ESTALE; rpc_parent[1] = 9; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && e.ino == 101 && opens == 1 && pins == 0);   /* wrong parent row */
    reset(); open_rc[0] = -ESTALE; rpc_mode[1] = S_IFDIR | 0755; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == 1 && pins == 0);  /* became a directory */
    reset(); open_rc[0] = -ESTALE; dir_x_rc[2] = dir_x_rc[3] = -EACCES; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && e.ino == 101 && opens == 1 && pins == 0);  /* search denied on the re-lookup */
    reset(); armed = 0; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == 0 && pins == 0);   /* unarmed: nothing added */
    reset(); rpc_mode[0] = S_IFDIR | 0755; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == 0);   /* not a regular file */
    reset(); k159_armed_n = 0; assert(efs_fuse_lookup_at(7, "f", &e) == 0 && opens == 0); k159_armed_n = 1;  /* nothing armed: counter gate */
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k159r-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-D_GNU_SOURCE', '-I' + str(root / 'tests'), '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=10)
print('K159 lookup retry block: held at once, re-looks-up while gone (bounded), parent checks repeated, nothing for unarmed PASS')
