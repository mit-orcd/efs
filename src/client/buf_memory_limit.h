#ifndef EFS_BUF_MEMORY_LIMIT_H
#define EFS_BUF_MEMORY_LIMIT_H
/* Startup-only cgroup-v2 bound. UINT64_MAX means no visible finite limit.
 * Walk ancestors: a leaf's "max" does not override its parent's ceiling.
 * The path arguments let tests use ordinary files, never change host cgroups. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <limits.h>
static inline uint64_t efs_buf_cgroup_limit_at(const char *membership, const char *root)
{
    FILE *f=fopen(membership,"r");
    if(!f)return UINT64_MAX;
    char line[PATH_MAX],path[PATH_MAX],file[PATH_MAX];
    int found=0;
    while(fgets(line,sizeof(line),f)) {
        if(strncmp(line,"0::/",4))continue;
        line[strcspn(line,"\r\n")]=0;
        const char *part=line+3;
        if(strstr(part,"/../") || strstr(part,"/./") ||
           (strlen(part)>=3 && !strcmp(part+strlen(part)-3,"/..")) ||
           (strlen(part)>=2 && !strcmp(part+strlen(part)-2,"/.")))break;
        int n=snprintf(path,sizeof(path),"%s%s",root,part);
        if(n>0 && (size_t)n<sizeof(path))found=1;
        break;
    }
    fclose(f);
    if(!found)return UINT64_MAX;
    size_t base=strlen(root),n=strlen(path);
    while(n>base && path[n-1]=='/')path[--n]=0;
    uint64_t limit=UINT64_MAX;
    for(;;) {
        int len=snprintf(file,sizeof(file),"%s/memory.max",path);
        if(len<=0 || (size_t)len>=sizeof(file))return UINT64_MAX;
        f=fopen(file,"r");
        if(f) {
            if(fgets(line,sizeof(line),f)) {
                line[strcspn(line,"\r\n")]=0;
                if(strcmp(line,"max")) {
                    char *end;errno=0;
                    unsigned long long value=strtoull(line,&end,10);
                    while(*end==' ' || *end=='\n' || *end=='\r')end++;
                    if(errno || end==line || *end || line[0]=='-')value=0;
                    if(value<limit)limit=value;
                }
            } else limit=0;
            fclose(f);
        }
        if(n<=base)break;
        char *slash=strrchr(path,'/');
        if(!slash || (size_t)(slash-path)<base)break;
        *slash=0;n=(size_t)(slash-path);
    }
    return limit;
}
/* Keep half of the enforced resident limit for stacks, FUSE, transport,
 * mappings and non-body metadata. Preserve write/drain/read proportions;
 * round down to whole allocation quanta, with separate progress headrooms.
 * This bounds this pool, not the entire process. No durability is discarded. */
static inline void efs_buf_fit_memory(uint64_t memory, uint64_t quantum,
                               uint64_t *hard, uint64_t *drain,uint64_t *read)
{
    uint64_t total=*hard+*drain+*read;
    if(memory==UINT64_MAX || total<=memory/2)return;
    uint64_t units=memory/2/quantum;
    if(units<3){*hard=*drain=*read=0;return;}
    uint64_t hw=*hard/quantum,dw=*drain/quantum,rw=*read/quantum;
    uint64_t weights=hw+dw+rw;
    if(!weights){*hard=*drain=*read=0;return;}
    uint64_t d=units*dw/weights,r=units*rw/weights;
    if(!d)d=1;
    if(!r)r=1;
    *hard=(units-d-r)*quantum;*drain=d*quantum;*read=r*quantum;
}
#endif
