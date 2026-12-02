#!/usr/bin/env python3
"""Production efs-fuse defaults and the refused `suid` option (K220), against the real libfuse parser."""
from pathlib import Path
import os,shlex,subprocess,tempfile,sys
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse')
a=s.index('static int efs_fuse_parse_cmdline(');f=s[a:s.index('\n}',a)+2]
try:
 flags=shlex.split(subprocess.check_output(['pkg-config','--cflags','--libs','fuse3'],text=True,stderr=subprocess.DEVNULL))
except (OSError,subprocess.CalledProcessError):
 print('NOTRUN: real FUSE worker parser: fuse3 pkg-config unavailable on this platform');sys.exit(0)
code=r'''
#define FUSE_USE_VERSION 312
#include <fuse_lowlevel.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
'''+f+r'''
static void check(int argc,char **argv,unsigned max,unsigned idle){
 struct fuse_args a=FUSE_ARGS_INIT(argc,argv);struct fuse_cmdline_opts o;
 assert(!efs_fuse_parse_cmdline(&a,&o));
 assert(o.max_threads==max && o.max_idle_threads==idle);
 struct fuse_lowlevel_ops ops={0};
 struct fuse_session *se=fuse_session_new(&a,&ops,sizeof(ops),NULL);
 assert(se);fuse_session_destroy(se);
 free(o.mountpoint);fuse_opt_free_args(&a);
}
static void refused(int argc,char **argv){
 struct fuse_args a=FUSE_ARGS_INIT(argc,argv);struct fuse_cmdline_opts o;
 assert(efs_fuse_parse_cmdline(&a,&o)==-1);
 fuse_opt_free_args(&a);
}
int main(void){
 char *plain[]={"efs-fuse","/tmp"};check(2,plain,128,8);
 char *explicit[]={"efs-fuse","-o","max_threads=4,max_idle_threads=1","/tmp"};check(4,explicit,4,1);
 char *zero[]={"efs-fuse","-omax_threads=0,max_idle_threads=0","/tmp"};check(3,zero,0,0);
 char *help[]={"efs-fuse","--help"};check(2,help,128,8);
 /* K220: `suid` anywhere refuses, whatever precedes or follows it. */
 char *s1[]={"efs-fuse","-o","suid","/tmp"};refused(4,s1);
 char *s2[]={"efs-fuse","/tmp","-osuid"};refused(3,s2);
 char *s3[]={"efs-fuse","/tmp","-o","rw,suid,dev"};refused(4,s3);
 /* What mount(8) and /etc/fstab pass for `-o rw` and `-o rw,suid`. */
 char *s4[]={"efs-fuse","/tmp","-o","rw,dev,suid"};refused(4,s4);
 char *s5[]={"efs-fuse","/tmp","-o","rw,suid,dev,suid"};refused(4,s5);
 char *s6[]={"efs-fuse","/tmp","-o","nosuid","-o","suid"};refused(6,s6);
 char *s7[]={"efs-fuse","/tmp","-osuid,nosuid"};refused(3,s7);
 char *nosuid[]={"efs-fuse","/tmp","-o","rw,nosuid,dev"};check(4,nosuid,128,8);
 char *named[]={"efs-fuse","/tmp","-ofsname=suid"};check(3,named,128,8);
 puts("real FUSE parser: bounded defaults, explicit/zero precedence, help and refused suid PASS");
}
'''
def run(source):
 with tempfile.TemporaryDirectory(prefix='efs-fuse-options-') as d:
  p=Path(d)/'t.c';p.write_text(source);binary=p.with_suffix('')
  subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror',str(p),'-o',str(binary)]+flags,check=True)
  return subprocess.run([str(binary)],capture_output=True,text=True)
r=run(code);print(r.stdout,end='');print(r.stderr,end='',file=sys.stderr)
assert r.returncode==0,'production option parsing failed'
mutant=code.replace('if(suid) {','if(0) {');assert mutant!=code,'suid mutant did not apply'
assert run(mutant).returncode!=0,'suid accepted: mutant survived'
print('PASS suid refusal: 1 mutant killed')
