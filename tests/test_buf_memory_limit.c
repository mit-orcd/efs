#include <assert.h>
#include "test_tmpdir.h"
#include <sys/stat.h>
#include <unistd.h>
#include "../src/client/buf_memory_limit.h"
static void put(const char *path,const char *s){FILE *f=fopen(path,"w");assert(f);assert(fputs(s,f)>=0);assert(!fclose(f));}
int main(void)
{
 char temp[EFS_TEST_PATH];
 efs_test_path(temp,sizeof(temp),"efs-buf-limit-XXXXXX");assert(efs_test_mkdtemp(temp));
 char membership[PATH_MAX],root[PATH_MAX],parent[PATH_MAX],leaf[PATH_MAX],file[PATH_MAX];
 snprintf(membership,sizeof(membership),"%s/membership",temp);snprintf(root,sizeof(root),"%s/root",temp);assert(!mkdir(root,0700));
 snprintf(parent,sizeof(parent),"%s/root/p",temp);assert(!mkdir(parent,0700));snprintf(leaf,sizeof(leaf),"%s/root/p/c",temp);assert(!mkdir(leaf,0700));
 put(membership,"0::/p/c\n");snprintf(file,sizeof(file),"%s/root/p/c/memory.max",temp);put(file,"max\n");
 snprintf(file,sizeof(file),"%s/root/p/memory.max",temp);put(file,"262144000\n");
 assert(efs_buf_cgroup_limit_at(membership,root)==262144000);
 snprintf(file,sizeof(file),"%s/root/p/c/memory.max",temp);put(file,"67108864\n");assert(efs_buf_cgroup_limit_at(membership,root)==67108864);
 put(file,"invalid\n");assert(efs_buf_cgroup_limit_at(membership,root)==0);
 put(file,"maxjunk\n");assert(efs_buf_cgroup_limit_at(membership,root)==0);
 put(file,"max\n");put(membership,"0::/../../outside\n");assert(efs_buf_cgroup_limit_at(membership,root)==0);
 put(membership,"7:memory:/p/c\n");assert(efs_buf_cgroup_limit_at(membership,root)==UINT64_MAX);
 /* A subtree mount must subtract its hierarchy root exactly once. */
 char mounts[PATH_MAX],record[4*PATH_MAX];
 snprintf(mounts,sizeof(mounts),"%s/mountinfo",temp);
 put(membership,"0::/p/c\n");
 snprintf(record,sizeof(record),"42 1 0:1 /p %s rw - cgroup2 cgroup rw\n",parent);
 put(mounts,record);assert(efs_buf_cgroup_limit(membership,mounts)==262144000);
 put(file,"67108864\n");
 assert(efs_buf_cgroup_limit(membership,mounts)==67108864);
 /* The original root+membership concatenation misses this leaf. */
 assert(efs_buf_cgroup_limit_at(membership,parent)==262144000);
 put(file,"max\n");
 /* Prefix /p is not an ancestor of /prefix. */
 put(membership,"0::/prefix/c\n");assert(efs_buf_cgroup_limit(membership,mounts)==0);
 /* Cgroup namespace root: membership and mount root both become /. */
 put(membership,"0::/\n");
 snprintf(record,sizeof(record),"42 1 0:1 / %s rw - cgroup2 cgroup rw\n",parent);
 put(mounts,record);assert(efs_buf_cgroup_limit(membership,mounts)==262144000);
 /* Nonstandard mountpoint, inherited root limit and unlimited leaf. */
 put(membership,"0::/c\n");assert(efs_buf_cgroup_limit(membership,mounts)==262144000);
 put(file,"+123\n");assert(efs_buf_cgroup_limit(membership,mounts)==0);
 put(file,"18446744073709551616\n");assert(efs_buf_cgroup_limit(membership,mounts)==0);
 put(file,"max\n");
 char escaped[]="/mount\\040with\\134escape";
 assert(efs_buf_mount_unescape(escaped));assert(!strcmp(escaped,"/mount with\\escape"));
 char invalid[]="/bad\\0";assert(!efs_buf_mount_unescape(invalid));
 /* Discovery errors are not unlimited; valid v1 remains unchanged. */
 assert(efs_buf_cgroup_limit("/nonexistent-efs-cgroup-membership",mounts)==0);
 put(membership,"");assert(efs_buf_cgroup_limit(membership,mounts)==0);
 put(membership,"7:memory:/p/c\nnot membership\n");assert(efs_buf_cgroup_limit(membership,mounts)==0);
 put(membership,"not membership\n");assert(efs_buf_cgroup_limit(membership,mounts)==0);
 assert(efs_buf_cgroup_limit(root,mounts)==0); /* directory read error */
 put(membership,"0::relative-invalid\n");assert(efs_buf_cgroup_limit(membership,mounts)==0);
 put(membership,"7:memory:/p/c\n");assert(efs_buf_cgroup_limit(membership,mounts)==UINT64_MAX);
 put(membership,"0::/\n");
 snprintf(record,sizeof(record),"42 1 0:1 /.. %s rw - cgroup2 cgroup rw\n",parent);
 put(mounts,record);assert(efs_buf_cgroup_limit(membership,mounts)==0);
 unlink(mounts);
 uint64_t h=256ull<<20,d=64ull<<20,r=64ull<<20;
 efs_buf_fit_memory(250ull<<20,128*1024,&h,&d,&r);assert(h+d+r<=125ull<<20);assert(h && d && r);
 h=256ull<<20;d=r=64ull<<20;efs_buf_fit_memory(UINT64_MAX,128*1024,&h,&d,&r);assert(h==256ull<<20 && d==64ull<<20 && r==64ull<<20);
 h=256ull<<20;d=r=64ull<<20;efs_buf_fit_memory(64ull<<20,128*1024,&h,&d,&r);assert(h+d+r<=32ull<<20 && h && d && r);
 /* Explicit smaller budgets stay exact; large overrides still fit. */
 h=3*128*1024;d=r=128*1024;
 efs_buf_fit_memory(64ull<<20,128*1024,&h,&d,&r);
 assert(h==3*128*1024 && d==128*1024 && r==128*1024);
 h=4ull<<30;d=r=1ull<<30;
 efs_buf_fit_memory(250ull<<20,128*1024,&h,&d,&r);
 assert(h+d+r<=125ull<<20 && h && d && r);
 /* Below three quanta no progress reserve can be promised. */
 h=256ull<<20;d=r=64ull<<20;
 efs_buf_fit_memory(5*128*1024,128*1024,&h,&d,&r);assert(!h && !d && !r);
 h=256ull<<20;d=r=64ull<<20;
 efs_buf_fit_memory(6*128*1024,128*1024,&h,&d,&r);
 assert(h==128*1024 && d==128*1024 && r==128*1024);
 h=32ull<<20;d=1ull<<30;r=32ull<<20;
 efs_buf_fit_memory(6*128*1024,128*1024,&h,&d,&r);
 assert(h==128*1024 && d==128*1024 && r==128*1024);
 unlink(file);snprintf(file,sizeof(file),"%s/root/p/memory.max",temp);unlink(file);unlink(membership);rmdir(leaf);rmdir(parent);rmdir(root);rmdir(temp);
 puts("PASS: ancestor ceilings, malformed limits, containment, budget scaling");return 0;
}
