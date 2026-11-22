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
/* Only kernel-produced absolute paths are accepted. */
static inline int efs_buf_cgroup_path(const char *p)
{
    if (*p != '/') return 0;
    for (const char *q=p; *q;) {
        while (*q=='/') q++;
        const char *end=strchr(q,'/');
        size_t n=end ? (size_t)(end-q) : strlen(q);
        if ((n==1 && q[0]=='.') || (n==2 && q[0]=='.' && q[1]=='.')) return 0;
        if (!end) break;
        q=end;
    }
    return 1;
}
static inline int efs_buf_cgroup_member(const char *membership, char *path, size_t cap)
{
    FILE *f=fopen(membership,"r");
    if (!f) return -1;
    char line[PATH_MAX]; int found=-1;
    while (fgets(line,sizeof(line),f)) {
        if (strncmp(line,"0::",3)) {
            found=-1;
            char *end=NULL; errno=0;
            long hierarchy=strtol(line,&end,10);
            char *path=(end && *end==':') ? strchr(end+1,':') : NULL;
            if (errno || hierarchy<=0 || !path || !strchr(line,'\n')) break;
            path[strcspn(path,"\r\n")]=0;
            if (!efs_buf_cgroup_path(path+1)) break;
            found=0; continue;
        }
        found=-1;
        /* A truncated record is not a shorter cgroup name. */
        if (!strchr(line,'\n') && !feof(f)) break;
        line[strcspn(line,"\r\n")]=0;
        size_t n=strlen(line+3);
        if (n<cap && efs_buf_cgroup_path(line+3)) {
            memcpy(path,line+3,n+1); found=1;
        }
        break;
    }
    if (ferror(f)) found=-1;
    fclose(f); return found;
}
static inline uint64_t efs_buf_cgroup_walk(const char *root, const char *relative)
{
    char path[PATH_MAX],file[PATH_MAX],line[128];
    int len=snprintf(path,sizeof(path),"%s%s",root,relative);
    if (len<=0 || (size_t)len>=sizeof(path)) return 0;
    size_t base=strlen(root),n=strlen(path);
    while (base>1 && root[base-1]=='/') base--;
    while (n>base && path[n-1]=='/') path[--n]=0;
    uint64_t limit=UINT64_MAX;
    for (;;) {
        len=snprintf(file,sizeof(file),"%s/memory.max",path);
        if (len<=0 || (size_t)len>=sizeof(file)) return 0;
        FILE *f=fopen(file,"r");
        if (f) {
            if (!fgets(line,sizeof(line),f)) limit=0;
            else {
                line[strcspn(line,"\r\n")]=0;
                if (strcmp(line,"max")) {
                    char *end; errno=0;
                    unsigned long long value=strtoull(line,&end,10);
                    if (errno || end==line || *end || line[0]<'0' || line[0]>'9') value=0;
                    if (value<limit) limit=value;
                }
            }
            fclose(f);
        } else if (errno!=ENOENT) return 0;
        /* memory.max is absent at the hierarchy root and can also be absent
         * when the memory controller is not enabled in this subtree. */
        if (n<=base) break;
        char *slash=strrchr(path,'/');
        if (!slash || (size_t)(slash-path)<base) break;
        *slash=0;n=(size_t)(slash-path);
    }
    return limit;
}
static inline uint64_t efs_buf_cgroup_limit_at(const char *membership,const char *root)
{
    char path[PATH_MAX];
    int member=efs_buf_cgroup_member(membership,path,sizeof(path));
    return member>0 ? efs_buf_cgroup_walk(root,path) :
        (member<0 ? 0 : UINT64_MAX);
}
/* mountinfo escapes whitespace and backslash with octal codes. */
static inline int efs_buf_mount_unescape(char *s)
{
    char *out=s;
    for (char *in=s; *in; in++) {
        if (*in=='\\') {
            if (!in[1] || !in[2] || !in[3] ||
                in[1]<'0' || in[1]>'7' || in[2]<'0' || in[2]>'7' ||
                in[3]<'0' || in[3]>'7') return 0;
            unsigned value=(in[1]-'0')*64+(in[2]-'0')*8+in[3]-'0';
            if (!value || value>255) return 0;
            *out++=(char)value; in+=3;
        } else *out++=*in;
    }
    *out=0; return 1;
}
static inline uint64_t efs_buf_cgroup_limit(const char *membership,const char *mountinfo)
{
    char member[PATH_MAX];
    int state=efs_buf_cgroup_member(membership,member,sizeof(member));
    if (state<=0) return state<0 ? 0 : UINT64_MAX;
    FILE *f=fopen(mountinfo,"r");
    if (!f) return 0; /* v2 detected, but cannot inspect its visible mounts */
    char line[4*PATH_MAX]; uint64_t limit=UINT64_MAX; int found=0;
    while (fgets(line,sizeof(line),f)) {
        if (!strchr(line,'\n') && !feof(f)) {
            int ch; while ((ch=fgetc(f))!=EOF && ch!='\n') {} continue;
        }
        char *sep=strstr(line," - cgroup2 ");
        if (!sep) continue;
        *sep=0;
        char *save=NULL,*field=strtok_r(line," ",&save),*root=NULL,*mount=NULL;
        for (int col=1;field;field=strtok_r(NULL," ",&save),col++) {
            if (col==4) root=field;
            if (col==5) { mount=field; break; }
        }
        if (!root || !mount || !efs_buf_mount_unescape(root) ||
            !efs_buf_mount_unescape(mount) || !efs_buf_cgroup_path(root) ||
            !efs_buf_cgroup_path(mount)) continue;
        size_t n=strlen(root); const char *relative;
        if (!strcmp(root,"/")) relative=member;
        else if (!strncmp(member,root,n) && (!member[n] || member[n]=='/')) relative=member+n;
        else continue;
        uint64_t value=efs_buf_cgroup_walk(mount,relative);
        if (value<limit) limit=value;
        found=1;
    }
    fclose(f);
    /* An unresolvable v2 mount must not silently restore the large default. */
    return found ? limit : 0;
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
    /* Reserve progress for all three roles before dividing the remainder. */
    uint64_t d=1+(units-3)*dw/weights,r=1+(units-3)*rw/weights;
    *hard=(units-d-r)*quantum;*drain=d*quantum;*read=r*quantum;
}
#endif
