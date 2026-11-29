#!/usr/bin/env python3
"""Store mkdir wrappers: exact bounds, syscall contract and real filesystem errors."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
header = (root / 'include/efs/mkdir.h').read_text()
pre = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int calls, fail_at, failure;
static char paths[8][2048];
static int probe_mkdir(const char *p, mode_t mode) {
 assert(mode==0755); assert(calls<8); strcpy(paths[calls++],p);
 if(calls==fail_at){errno=failure;return -1;}return 0;
}
#define mkdir probe_mkdir
#include "efs/mkdir.h"
#undef mkdir
'''
post = r'''
int main(void) {
 char path[LIMIT+1];
 errno=EDOM;assert(mkdir_p("")==EFS_ERR_INVAL && errno==EDOM && !calls);
 memset(path,'x',LIMIT);path[LIMIT]=0;
 assert(mkdir_p(path)==EFS_ERR_INVAL && errno==EDOM && !calls);
 path[LIMIT-1]=0;assert(mkdir_p(path)==EFS_OK && calls==1);
 calls=0;assert(mkdir_p("/a//b/")==EFS_OK && calls==4);
 assert(!strcmp(paths[0],"/a") && !strcmp(paths[1],"/a/") && !strcmp(paths[3],"/a//b/"));
 calls=0;fail_at=1;failure=EEXIST;errno=0;
 assert(mkdir_p("a/b")==EFS_OK && calls==2 && errno==EEXIST);
 calls=0;failure=EACCES;assert(mkdir_p("a/b")==EFS_ERR_IO && calls==1 && errno==EACCES);
 calls=0;fail_at=2;failure=ENOSPC;assert(mkdir_p("a/b/c")==EFS_ERR_IO && calls==2 && errno==ENOSPC);
 /* Direct common-helper calls exercise the real filesystem without interposition. */
 char buf[1024]; assert(!mkdir("existing",0755));
 assert(efs_mkdir_p_real("existing/nested/leaf",buf,sizeof(buf))==EFS_OK);
 errno=0;assert(efs_mkdir_p_real("existing/nested/leaf",buf,sizeof(buf))==EFS_OK && errno==EEXIST);
 FILE *f=fopen("file","w");assert(f);assert(!fclose(f));
 errno=0;assert(efs_mkdir_p_real("file",buf,sizeof(buf))==EFS_OK && errno==EEXIST);
 errno=0;assert(efs_mkdir_p_real("file/child",buf,sizeof(buf))==EFS_ERR_IO && errno==ENOTDIR);
 puts("store mkdir contract PASS");return 0;
}
'''
cc = shlex.split(os.environ.get('CC', 'cc'))
with tempfile.TemporaryDirectory(prefix='efs-store-mkdir-') as td:
 p=Path(td)
 for source, macro in [('src/kv/kv_lsm.c','KV_LSM_PATH_MAX'),('src/raft/raft_disk.c','RAFT_DISK_PATH_MAX')]:
  text=(root/source).read_text()
  wrapper=re.search(r'static int mkdir_p\(const char \*path\)\n\{.*?\n\}',text,re.S).group()
  internal=root/('src/kv/kv_lsm_internal.h' if 'kv/' in source else 'src/raft/raft_disk_internal.h')
  limit=re.search(r'#define '+macro+r'\s+(\d+)',internal.read_text()).group(1)
  for variant, body in [('positive',header),('bound',header.replace('n >= capacity','n >= capacity - 1')),('error',header.replace('errno != EEXIST','errno == EEXIST'))]:
   inc=p/'efs';inc.mkdir(exist_ok=True);(inc/'mkdir.h').write_text(body)
   # Include a second copy under a new name to exercise real mkdir too.
   real=header.replace('EFS_MKDIR_H','EFS_MKDIR_REAL_H').replace('efs_mkdir_p(', 'efs_mkdir_p_real(')
   code=pre+f'\n#define LIMIT {limit}\n#define {macro} LIMIT\n'+wrapper+'\n'+real+post
   (p/'test.c').write_text(code)
   subprocess.run(cc+cflags()+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(p),'-I'+str(root/'include'),str(p/'test.c'),'-o',str(p/'test')],check=True)
   run=p/(macro+variant);run.mkdir()
   result=subprocess.run(wrap()+[str(p/'test')],cwd=run,capture_output=True,timeout=timeout(10))
   if variant=='positive':
    assert result.returncode==0,result.stderr.decode()
   else:
    oracle = b'mkdir_p(path)==EFS_OK' if variant=='bound' else b'mkdir_p("a/b")==EFS_OK'
    assert result.returncode!=0 and oracle in result.stderr,(variant,result.stderr)
    assert not any(marker in result.stderr for marker in (b'ERROR: AddressSanitizer', b'ERROR: LeakSanitizer', b'WARNING: ThreadSanitizer', b'runtime error:')),(variant,result.stderr)
   print(source,variant,'PASS' if variant=='positive' else 'mutant rejected')
