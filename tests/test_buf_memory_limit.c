#include <assert.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../src/client/buf_memory_limit.h"
static void put(const char *path,const char *s){FILE *f=fopen(path,"w");assert(f);assert(fputs(s,f)>=0);assert(!fclose(f));}
int main(void)
{
 char temp[]="/tmp/efs-buf-limit-XXXXXX";assert(mkdtemp(temp));
 char membership[PATH_MAX],root[PATH_MAX],parent[PATH_MAX],leaf[PATH_MAX],file[PATH_MAX];
 snprintf(membership,sizeof(membership),"%s/membership",temp);snprintf(root,sizeof(root),"%s/root",temp);assert(!mkdir(root,0700));
 snprintf(parent,sizeof(parent),"%s/root/p",temp);assert(!mkdir(parent,0700));snprintf(leaf,sizeof(leaf),"%s/root/p/c",temp);assert(!mkdir(leaf,0700));
 put(membership,"0::/p/c\n");snprintf(file,sizeof(file),"%s/root/p/c/memory.max",temp);put(file,"max\n");
 snprintf(file,sizeof(file),"%s/root/p/memory.max",temp);put(file,"262144000\n");
 assert(efs_buf_cgroup_limit_at(membership,root)==262144000);
 snprintf(file,sizeof(file),"%s/root/p/c/memory.max",temp);put(file,"67108864\n");assert(efs_buf_cgroup_limit_at(membership,root)==67108864);
 put(file,"invalid\n");assert(efs_buf_cgroup_limit_at(membership,root)==0);
 put(file,"maxjunk\n");assert(efs_buf_cgroup_limit_at(membership,root)==0);
 put(file,"max\n");put(membership,"0::/../../outside\n");assert(efs_buf_cgroup_limit_at(membership,root)==UINT64_MAX);
 put(membership,"7:memory:/p/c\n");assert(efs_buf_cgroup_limit_at(membership,root)==UINT64_MAX);
 uint64_t h=256ull<<20,d=64ull<<20,r=64ull<<20;
 efs_buf_fit_memory(250ull<<20,128*1024,&h,&d,&r);assert(h+d+r<=125ull<<20);assert(h && d && r);
 h=256ull<<20;d=r=64ull<<20;efs_buf_fit_memory(UINT64_MAX,128*1024,&h,&d,&r);assert(h==256ull<<20 && d==64ull<<20 && r==64ull<<20);
 h=256ull<<20;d=r=64ull<<20;efs_buf_fit_memory(64ull<<20,128*1024,&h,&d,&r);assert(h+d+r<=32ull<<20 && h && d && r);
 unlink(file);snprintf(file,sizeof(file),"%s/root/p/memory.max",temp);unlink(file);unlink(membership);rmdir(leaf);rmdir(parent);rmdir(root);rmdir(temp);
 puts("PASS: ancestor ceilings, malformed limits, containment, budget scaling");return 0;
}
