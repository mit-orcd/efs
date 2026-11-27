/* Qualification observer only: serialize destructive namespace operations
 * against an unchanged disk scan. No EFS binary or scanner changes.
 * Each operation owns a fresh flock description. atfork prevents a child
 * from retaining another thread's in-flight lock after fork without exec. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/openat2.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <pthread.h>
#include <stdlib.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static pthread_once_t once = PTHREAD_ONCE_INIT;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static _Thread_local unsigned depth;
static _Thread_local int held = -1;
static int (*u)(const char *), (*rd)(const char *), (*rm)(const char *);
static int (*ua)(int,const char *,int), (*rn)(const char *,const char *);
static int (*ra)(int,const char *,int,const char *);
static int (*ra2)(int,const char *,int,const char *,unsigned);
static void before_fork(void) { pthread_mutex_lock(&mu); }
static void after_fork(void) { pthread_mutex_unlock(&mu); }
static void init(void)
{
    *(void **)(&u)=dlsym(RTLD_NEXT,"unlink");
    *(void **)(&rd)=dlsym(RTLD_NEXT,"rmdir");
    *(void **)(&rm)=dlsym(RTLD_NEXT,"remove");
    *(void **)(&ua)=dlsym(RTLD_NEXT,"unlinkat");
    *(void **)(&rn)=dlsym(RTLD_NEXT,"rename");
    *(void **)(&ra)=dlsym(RTLD_NEXT,"renameat");
    *(void **)(&ra2)=dlsym(RTLD_NEXT,"renameat2");
    pthread_atfork(before_fork,after_fork,after_fork);
}
/* The scanner excludes mounted views before entering their filesystem. Do
 * the same kernel NO_XDEV probe before locking: a FUSE request may deliberately
 * wait longer than the scan deadline. Never issue stat/statfs to that mount.
 * Anything other than a proven crossing remains coordinated (fail closed). */
static int excluded_mount(int dirfd, const char *path)
{
    int saved=errno, excluded=0, base=-1, probe=-1;
    char absolute[PATH_MAX], directory[PATH_MAX], link[64];
    const char *root=getenv("QUAL_DISK_ROOT");
    const char *dev=getenv("QUAL_DISK_DEV");
    if (!root || !dev || !path || !*path) goto done;
    if (*path=='/') {
        if (snprintf(absolute,sizeof absolute,"%s",path)>=(int)sizeof absolute) goto done;
    } else {
        if (dirfd==AT_FDCWD) {
            if (!getcwd(directory,sizeof directory)) goto done;
        } else {
            snprintf(link,sizeof link,"/proc/self/fd/%d",dirfd);
            ssize_t n=readlink(link,directory,sizeof directory-1);
            if (n<0 || n>=(ssize_t)sizeof directory-1) goto done;
            directory[n]=0;
        }
        if (snprintf(absolute,sizeof absolute,"%s/%s",directory,path)>=(int)sizeof absolute) goto done;
    }
    size_t n=strlen(root);
    if (strncmp(root,absolute,n) || absolute[n]!='/') goto done;
    /* A crossing followed by .. could return to native storage. */
    const char *rel=absolute+n+1;
    if (!strcmp(rel,"..") || !strncmp(rel,"../",3) || strstr(rel,"/../") ||
        (strlen(rel)>=3 && !strcmp(rel+strlen(rel)-3,"/.."))) goto done;
    base=open(root,O_PATH|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    struct stat st;
    if (base<0 || fstat(base,&st) || (unsigned long long)st.st_dev!=strtoull(dev,NULL,10)) goto done;
    struct open_how how={.flags=O_PATH|O_NOFOLLOW|O_CLOEXEC,.resolve=RESOLVE_NO_XDEV};
    probe=(int)syscall(SYS_openat2,base,rel,&how,sizeof how);
    excluded=probe<0 && errno==EXDEV;
done:
    if (probe>=0) close(probe);
    if (base>=0) close(base);
    errno=saved;
    return excluded;
}
static int enter(void)
{
    pthread_once(&once,init);
    if (depth++) return 0;
    pthread_mutex_lock(&mu);
    const char *path=getenv("QUAL_DISK_LOCK");
    const char *dev=getenv("QUAL_DISK_DEV"), *ino=getenv("QUAL_DISK_INO");
    struct stat st;
    int fd=-1;
    if (!path || !dev || !ino) goto fail;
    fd=open(path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    if (fd<0 || fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_uid!=geteuid() ||
        st.st_nlink!=1 || (st.st_mode&0777)!=0600 ||
        (unsigned long long)st.st_dev!=strtoull(dev,NULL,10) ||
        (unsigned long long)st.st_ino!=strtoull(ino,NULL,10)) goto fail;
    if (flock(fd,LOCK_SH)) goto fail;
    /* A replaced pathname is never silently accepted as the run's lock. */
    struct stat now;
    if (lstat(path,&now) || now.st_dev!=st.st_dev || now.st_ino!=st.st_ino) goto fail;
    held=fd;
    return 0;
fail:
    if(fd>=0) close(fd);
    depth=0;
    pthread_mutex_unlock(&mu);
    errno=EIO;
    return -1;
}
static int leave(int result)
{
    int saved=errno;
    if (!--depth) {
        close(held); held=-1;
        pthread_mutex_unlock(&mu);
    }
    errno=saved;
    return result;
}
#define CALL(fn,args,skip) do { pthread_once(&once,init); \
    if(skip){if(fn)return fn args;errno=ENOSYS;return -1;} \
    if(enter())return -1; int rc; \
    if(fn)rc=fn args;else{errno=ENOSYS;rc=-1;}return leave(rc); } while(0)
int unlink(const char *p) { CALL(u,(p),excluded_mount(AT_FDCWD,p)); }
int rmdir(const char *p) { CALL(rd,(p),excluded_mount(AT_FDCWD,p)); }
int remove(const char *p) { CALL(rm,(p),excluded_mount(AT_FDCWD,p)); }
int unlinkat(int d,const char *p,int f) { CALL(ua,(d,p,f),excluded_mount(d,p)); }
int rename(const char *a,const char *b) { CALL(rn,(a,b),excluded_mount(AT_FDCWD,a)&&excluded_mount(AT_FDCWD,b)); }
int renameat(int a,const char *p,int b,const char *q) { CALL(ra,(a,p,b,q),excluded_mount(a,p)&&excluded_mount(b,q)); }
int renameat2(int a,const char *p,int b,const char *q,unsigned f) { CALL(ra2,(a,p,b,q,f),excluded_mount(a,p)&&excluded_mount(b,q)); }
