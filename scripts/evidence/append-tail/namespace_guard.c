/* Qualification observer only: serialize destructive namespace operations
 * against an unchanged disk scan. No EFS binary or scanner changes.
 * Each operation owns a fresh flock description. atfork prevents a child
 * from retaining another thread's in-flight lock after fork without exec. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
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
#define CALL(fn,args) do { if(enter())return -1; int rc; \
    if(fn)rc=fn args;else{errno=ENOSYS;rc=-1;}return leave(rc); } while(0)
int unlink(const char *p) { CALL(u,(p)); }
int rmdir(const char *p) { CALL(rd,(p)); }
int remove(const char *p) { CALL(rm,(p)); }
int unlinkat(int d,const char *p,int f) { CALL(ua,(d,p,f)); }
int rename(const char *a,const char *b) { CALL(rn,(a,b)); }
int renameat(int a,const char *p,int b,const char *q) { CALL(ra,(a,p,b,q)); }
int renameat2(int a,const char *p,int b,const char *q,unsigned f) { CALL(ra2,(a,p,b,q,f)); }
