#!/usr/bin/env python3
"""K140: recovery (rv_ledgers, the actual function sliced from src/server/recovery.c) sweeps stream
certificates and crashed-seal temporaries at startup, also on a member that has no meta/put-session
directory. Deleting the call, or returning before it on ENOENT, leaves the planted files."""
from sanitize_env import libefs  # K416: the libefs.a this harness links
import os, shlex, shutil, subprocess, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('RECOVERY_SOURCE', root/'src/server/recovery.c')).read_text()
a = s.index('static int rv_ledgers(void)')
b = s.index('\n/* ---- local fragments ---- */', a)
code = r'''
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "%s"
static struct {struct efsd_server *s;} rv;
static int rv_fail(const char *fmt,...) {(void)fmt;return -1;}
#define efs_telemetry_log(...) ((void)0)
''' % (root/'src/server/put_fence.c') + s[a:b] + r'''
static void plant(const char *dir,const char *name){
 char p[4096];snprintf(p,sizeof(p),"%s/meta/put-stream/%s",dir,name);
 FILE *f=fopen(p,"wb");assert(f&&fputs("x",f)>=0&&!fclose(f));}
static int exists(const char *dir,const char *name){
 char p[4096];snprintf(p,sizeof(p),"%s/meta/put-stream/%s",dir,name);return access(p,F_OK)==0;}
int main(int argc,char **argv) {
 assert(argc==2);struct efsd_server *server=calloc(1,sizeof(*server));assert(server);
 server->storage_path_count=1;strcpy(server->storage_paths[0],argv[1]);rv.s=server;
 char d[4096];snprintf(d,sizeof(d),"%s/meta",argv[1]);assert(!mkdir(d,0755));
 snprintf(d,sizeof(d),"%s/meta/put-stream",argv[1]);assert(!mkdir(d,0755));
 char name[96];snprintf(name,sizeof(name),"01020304%024d.00000001.00000000.tmp.abcdef",0);
 /* 1: no meta/put-session directory at all (the ENOENT path of rv_ledgers) */
 plant(argv[1],name);assert(exists(argv[1],name));
 assert(!rv_ledgers());
 assert(!exists(argv[1],name) && "startup left a stream temporary (no session directory)");
 /* 2: an empty session directory (the normal path) */
 snprintf(d,sizeof(d),"%s/meta/put-session",argv[1]);assert(!mkdir(d,0755));
 plant(argv[1],name);assert(exists(argv[1],name));
 assert(!rv_ledgers());
 assert(!exists(argv[1],name) && "startup left a stream temporary");
 puts("recovery stream sweep: temporary removed with and without a session directory PASS");
 return 0;
}
'''
d = Path(tempfile.mkdtemp(prefix='efs-recovery-stream-'))
p = d/'test.c'; p.write_text(code); store = d/'store'; store.mkdir()
flags=['-std=gnu11','-D_GNU_SOURCE','-O1','-g','-I'+str(root/'include'),'-I'+str(root/'src/server'),'-I'+str(root/'src/common'),'-I'+str(root/'deps/blake3')]
subprocess.run(shlex.split(os.environ.get('CC','cc'))+flags+[str(p),libefs(),'-lpthread','-lm','-ldl','-o',str(d/'test')],check=True)
subprocess.run([str(d/'test'),str(store)],check=True,timeout=30)
shutil.rmtree(d)
