#!/usr/bin/env python3
"""A write() under exclusive cache rights was staged into a part taken back while its upload was still out.

Only a shared-mode write() read the mark. fsync() on a record refused for good (D86) sets it in any mode, and the
discard at that upload's end drops the whole entry, the bytes of the later write() too: it returned its count and the
next fsync() can return 0. Sliced: both production write callbacks and efs_dcache_taken_back_pending(), in the
harness of test_write_privileges.py (its delegation is exclusive)."""
from pathlib import Path
import os, re, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
base = (root / 'tests/test_write_privileges.py').read_text()
ns = {'__file__': str(root / 'tests/test_write_privileges.py')}
exec(base.split('\nbody=')[0], ns)
s, fn = ns['s'], ns['fn']
w = (root / 'src/client/write.c').read_text()
a = w.index('\nint efs_dcache_taken_back_pending(')
pending = w[a:w.index('\n}', a) + 2]

cache = r'''
#include <pthread.h>
struct dcache_ent {int taken_back;};
static struct dcache_ent part[2];
static pthread_mutex_t part_mu=PTHREAD_MUTEX_INITIALIZER;
static unsigned g_taken_back;
static uint32_t fuse_chunk_size(void) {return 131072;}
static uint32_t dcache_slot(efs_ino_t i,uint32_t c) {(void)i;return c;}
static pthread_mutex_t *dcache_mu(uint32_t x) {(void)x;return &part_mu;}
static struct dcache_ent *dcache_find_meta(uint32_t x,efs_ino_t i,uint32_t c) {(void)i;(void)c;return x<2?&part[x]:NULL;}
'''
main = r'''
int main(void){
 struct fuse_file_info f={42,O_WRONLY};
 int bad=0;
 for(int vector=0;vector<2;vector++){
  struct fuse_bufvec v={3};
  for(int marked=0;marked<2;marked++){
   part[1].taken_back=marked;g_taken_back=(unsigned)marked;
   row.ino=42;row.mode=S_IFREG|0644;ctx.uid=100;writes=reply=0;
   const off_t off=131072+8192; /* in part 1 */
   if(vector)ll_write_buf_run((void*)1,42,&v,off,&f);else ll_write_run((void*)1,42,"abc",3,off,&f);
   const int want=marked?-EIO:3;
   if(reply!=want||writes!=!marked){
    printf("%s, part %s: write() returned %d, staged %d\n",vector?"write_buf":"write",marked?"taken back":"clean",reply,writes);
    bad=1;
   }
  }
 }
 /* Past the last part number there is: left to the store path, which answers -EFBIG (stubbed here). */
 g_taken_back=0;writes=reply=0;ll_write_run((void*)1,42,"abc",3,(off_t)UINT32_MAX*131072,&f);
 if(reply!=3||!writes){printf("past the last part: write() returned %d, staged %d\n",reply,writes);bad=1;}
 puts(bad?"a write() under exclusive rights was staged into a taken-back part":"PASS a taken-back part refuses both write callbacks under exclusive rights");
 return bad;
}
'''
helper = ''.join(fn(n) + '\n' for n in ('write_parts', 'write_taken_back') if n + '(' in s)
body = '\n'.join(fn(n) for n in ['fuse_kill_privileges', 'fuse_kill_write_privileges', 'fuse_write_errno',
                                 'fuse_write_remove_privileges'])
entries = '\n'.join(fn(n) for n in ['efs_fuse_write', 'efs_fuse_write_buf', 'll_write_run', 'll_write_buf_run',
                                    'efs_fuse_truncate_run', 'truncate_same_size_own', 'efs_fuse_truncate_ino'])
with tempfile.TemporaryDirectory(prefix='efs-write-taken-back-') as d:
    c = Path(d) / 'a.c'
    stubs = ('static void efs_dcache_truncate_scope(int on) { (void)on; }\n'  # truncate's, not on the write path
             'static void efs_dcache_truncate_unread(efs_ino_t i, uint64_t n) { (void)i; (void)n; }\n')
    c.write_text(re.sub(r'static int write_taken_back\([^\n]*\n', '', ns['pre']) + stubs + body + cache + pending + '\n' + helper + entries + main)
    subprocess.run([os.environ.get('CC', 'cc')] + ns['cflags']() + ['-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-Wno-unused-function', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(c), '-o', d + '/a'], check=True, timeout=120)
    sys.exit(subprocess.run(ns['wrap']() + [d + '/a'], timeout=20).returncode)
