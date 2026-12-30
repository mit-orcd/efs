#ifndef EFS_STOP_CONTROL_H
#define EFS_STOP_CONTROL_H
/* Private local control channel: quiesce mutations before draining, keeping
 * the serving mount alive on failure. Callback lifetime lasts through join. */
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <fcntl.h>
#include <pthread.h>
#include <poll.h>
#include <sys/file.h>
#include <stdint.h>
#include <errno.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <time.h>
#include "efs/tmpdir.h"
#ifndef EFS_STOP_MS
#define EFS_STOP_MS 60000u
#endif
/* HOLD connections a serving process parks for starts waiting on it (K425). */
#define EFS_STOP_PARK 4
#ifdef MSG_NOSIGNAL
#define EFS_STOP_NOSIG MSG_NOSIGNAL
#else
#define EFS_STOP_NOSIG 0
#endif
static struct {
    pthread_rwlock_t gate;
    pthread_t server, worker;
    int listener, started, worker_started, prepared;
    int claim; /* the start lock's descriptor + 1 from efs_stop_claim() to listen(); 0: none */
    int quit, quiesce, done, result, detached, forced;
    pthread_mutex_t control_mu;
    unsigned pending_opens; /* OPEN/CREATE admitted before quiesce and handed to another thread */
    uint64_t deadline;
    int (*drain)(uint64_t, int);
    char path[sizeof(((struct sockaddr_un *)0)->sun_path)];
    int wake[2]; /* finish writes one byte: the server thread leaves poll() at once */
    int parked[EFS_STOP_PARK], nparked; /* server thread only; closed by process exit */
    dev_t path_dev;ino_t path_ino; /* the bound socket: a path is ours to remove only while it names this */
    /* Stop record (A11 finding 1): the endpoint path with ".stop" for
     * ".sock". It outlives the endpoint, which remains reachable until
     * unmount flushes, settles and revokes have ended. efs_stop_exit()
     * removes it unless a stop tool sent DRAIN/FORCE and still awaits the
     * verdict (requested); that tool removes it after reading it (DI). */
    pthread_mutex_t status_mu;
    int requested;
    char status[sizeof(((struct sockaddr_un *)0)->sun_path)];
    char status_phase[24];
    uint64_t status_step, status_ms;
} g_stop = {.gate=PTHREAD_RWLOCK_INITIALIZER, .listener=-1,
            .status_mu=PTHREAD_MUTEX_INITIALIZER,
            .control_mu=PTHREAD_MUTEX_INITIALIZER};

/* S4/W122: set by efs-fuse; answers "SETTINGS" with the effective-settings
 * page (read-only, no quiesce). */
static size_t (*efs_stop_settings_text)(char *buf,size_t size);
/* K431: set by efs-fuse. Run once, after a FORCE (--force-discard) drain succeeded and was answered OK: the client
 * ends itself, so a stop does not wait for a file descriptor held on a lazily unmounted mount. Never run for DRAIN. */
static void (*efs_stop_exit_callback)(void);
static uint64_t efs_stop_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec*1000+ts.tv_nsec/1000000;
}
static int efs_stop_path(const char *mount, char *out, size_t len)
{
    /* Never stat/readlink the mounted path: startup has not entered the
     * FUSE loop yet, and an unresponsive mount must still be controllable.
     * Use the absolute mount pathname, with lexical dot/slash cleanup. */
    char absolute[PATH_MAX], canonical[PATH_MAX], cwd[PATH_MAX];
    if (mount[0]=='/') {
        if (snprintf(absolute,sizeof(absolute),"%s",mount)>=(int)sizeof(absolute))
            return -1;
    } else {
        if (!getcwd(cwd,sizeof(cwd)) ||
            snprintf(absolute,sizeof(absolute),"%s/%s",cwd,mount)>=(int)sizeof(absolute))
            return -1;
    }
    size_t used=1;
    canonical[0]='/';
    for (const char *p=absolute;*p;) {
        while(*p=='/')++p;
        const char *begin=p;
        while(*p && *p!='/')++p;
        size_t count=(size_t)(p-begin);
        if(!count || (count==1 && begin[0]=='.'))
            continue;
        if(count==2 && begin[0]=='.' && begin[1]=='.') {
            while(used>1 && canonical[used-1]!='/')--used;
            if(used>1)--used;
            continue;
        }
        if(used>1)canonical[used++]='/';
        memcpy(canonical+used,begin,count);used+=count;
    }
    canonical[used]=0;
    const char *name=canonical;
    uint64_t hash=14695981039346656037ull;
    for (const unsigned char *p=(const unsigned char *)name;*p;p++)
        hash=(hash^*p)*1099511628211ull;
    int n=efs_tmp_path(out,len,"efs-control-%016llx.sock",(unsigned long long)hash);
    return n<0 || n>=(int)len ? -1 : 0;
}
/* One line, replaced by rename so a reader sees a whole record:
 *   pid=P phase=NAME step=N total=T rc=R reason=TEXT
 * Phases: serving, flushing, draining, settling, revoking (step grows with
 * every shard), then done (rc=0) or failed (rc and reason). A new
 * (phase, step) is progress; the stop tooling waits while it advances.
 * Writes within one phase are kept to ten a second. */
/* K431: a --force-discard drain succeeded: the operator accepted the loss of what is unstored. */
static int efs_stop_force_discarded(void)
{
    return __atomic_load_n(&g_stop.forced,__ATOMIC_ACQUIRE);
}
static void efs_stop_status(const char *phase,uint64_t step,uint64_t total,
                            int rc,const char *reason)
{
    pthread_mutex_lock(&g_stop.status_mu);
    uint64_t now=efs_stop_now();
    int final=!strcmp(phase,"done") || !strcmp(phase,"failed");
    if(!g_stop.status[0] || (!final && !strcmp(phase,g_stop.status_phase) &&
                             step!=0 && now<g_stop.status_ms+100)) {
        pthread_mutex_unlock(&g_stop.status_mu);
        return;
    }
    char line[512],tmp[sizeof(g_stop.status)+32];
    int n=snprintf(line,sizeof(line),"pid=%ld phase=%s step=%llu total=%llu rc=%d reason=%s\n",
                   (long)getpid(),phase,(unsigned long long)step,
                   (unsigned long long)total,rc,reason && *reason ? reason : "-");
    if(n<0 || n>=(int)sizeof(line))
        n=(int)sizeof(line)-1,line[n-1]='\n';
    for(int i=0;i<n-1;i++)
        if(line[i]=='\n' || line[i]=='\r')line[i]=' ';
    if(snprintf(tmp,sizeof(tmp),"%s.%ld.tmp",g_stop.status,(long)getpid())<(int)sizeof(tmp)) {
        int fd=open(tmp,O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW|O_CLOEXEC,0600);
        if(fd>=0) {
            int ok=write(fd,line,(size_t)n)==n;
            close(fd);
            if(!ok || rename(tmp,g_stop.status)!=0)
                unlink(tmp);
        }
    }
    snprintf(g_stop.status_phase,sizeof(g_stop.status_phase),"%s",phase);
    g_stop.status_step=step;g_stop.status_ms=now;
    pthread_mutex_unlock(&g_stop.status_mu);
}
static void efs_stop_phase(const char *phase,uint64_t step,uint64_t total)
{
    efs_stop_status(phase,step,total,0,NULL);
}
static int efs_stop_socket(void)
{
    int fd=socket(AF_UNIX,SOCK_STREAM,0);
    if(fd>=0) {
        (void)fcntl(fd,F_SETFD,FD_CLOEXEC);
        struct timeval timeout={1,0};
        (void)setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout));
        (void)setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof(timeout));
#ifdef SO_NOSIGPIPE
        int on=1;
        (void)setsockopt(fd,SOL_SOCKET,SO_NOSIGPIPE,&on,sizeof(on));
#endif
    }
    return fd;
}
static void efs_stop_reply(int fd,const char *text)
{
#ifdef MSG_NOSIGNAL
    (void)send(fd,text,strlen(text),MSG_NOSIGNAL);
#else
    (void)send(fd,text,strlen(text),0);
#endif
}
static int efs_stop_mutation_enter(void)
{
    if (__atomic_load_n(&g_stop.quiesce,__ATOMIC_ACQUIRE))
        return 0;
    /* DRAIN may acquire the writer after our first quiesce check. A late
     * callback must refuse, never wait behind the gate held through unmount. */
    if (pthread_rwlock_tryrdlock(&g_stop.gate) != 0)
        return 0;
    if (__atomic_load_n(&g_stop.quiesce,__ATOMIC_ACQUIRE)) {
        pthread_rwlock_unlock(&g_stop.gate);
        return 0;
    }
    return 1;
}
/* The originating thread still holds a shared gate admission on transfer.
 * A continuation on any thread returns the transferred count after reply. */
static inline void efs_stop_pending_open(int holding)
{
    if (holding)
        __atomic_add_fetch(&g_stop.pending_opens, 1, __ATOMIC_RELEASE);
    else
        __atomic_sub_fetch(&g_stop.pending_opens, 1, __ATOMIC_RELEASE);
}

static void efs_stop_mutation_leave(void)
{
    pthread_rwlock_unlock(&g_stop.gate);
}
static void *efs_stop_worker(void *unused)
{
    (void)unused;
    g_stop.result=g_stop.drain(g_stop.deadline,0);
    __atomic_store_n(&g_stop.done,1,__ATOMIC_RELEASE);
    return NULL;
}
/* Only the server thread owns/releases the exclusive gate. A timed-out
 * drain continues owning its callback state; it can never free live jobs. */
static int efs_stop_prepare(int force)
{
    if(g_stop.prepared)
        return 0;
    if(g_stop.worker_started) {
        if(!__atomic_load_n(&g_stop.done,__ATOMIC_ACQUIRE))
            return -1;
        pthread_join(g_stop.worker,NULL);
        g_stop.worker_started=0;
    }
    uint64_t deadline=efs_stop_now()+EFS_STOP_MS;
    __atomic_store_n(&g_stop.quiesce,1,__ATOMIC_RELEASE);
    while(pthread_rwlock_trywrlock(&g_stop.gate)!=0) {
        if(efs_stop_now()>=deadline) {
            __atomic_store_n(&g_stop.quiesce,0,__ATOMIC_RELEASE);
            return -1;
        }
        usleep(1000);
    }
    /* The original callback registered each handoff while holding the
     * read gate. Holding the writer here excludes new handoffs. */
    while (__atomic_load_n(&g_stop.pending_opens, __ATOMIC_ACQUIRE)) {
        if (efs_stop_now() >= deadline) {
            pthread_rwlock_unlock(&g_stop.gate);
            __atomic_store_n(&g_stop.quiesce, 0, __ATOMIC_RELEASE);
            return -1;
        }
        usleep(1000);
    }
    int result;
    if(force)
        result=g_stop.drain(deadline,1);
    else {
        g_stop.deadline=deadline;
        __atomic_store_n(&g_stop.done,0,__ATOMIC_RELEASE);
        if(pthread_create(&g_stop.worker,NULL,efs_stop_worker,NULL)!=0)
            result=-1;
        else {
            g_stop.worker_started=1;
            while(!__atomic_load_n(&g_stop.done,__ATOMIC_ACQUIRE) &&
                  efs_stop_now()<deadline)
                usleep(1000);
            result=__atomic_load_n(&g_stop.done,__ATOMIC_ACQUIRE) ?
                        g_stop.result : -1;
        }
    }
    if(result==0) {
        if(force)__atomic_store_n(&g_stop.forced,1,__ATOMIC_RELEASE);
        g_stop.prepared=1;
        return 0; /* keep mutations quiesced through unmount */
    }
    pthread_rwlock_unlock(&g_stop.gate);
    __atomic_store_n(&g_stop.quiesce,0,__ATOMIC_RELEASE);
    return -1;
}
static void efs_stop_resume(void)
{
    if(g_stop.prepared) {
        g_stop.prepared=0;
        pthread_rwlock_unlock(&g_stop.gate);
    }
    __atomic_store_n(&g_stop.quiesce,0,__ATOMIC_RELEASE);
}
/* Close parked HOLD connections whose waiter hung up (or sent anything). */
static void efs_stop_reap(void)
{
    struct pollfd p[EFS_STOP_PARK];
    int n=g_stop.nparked,k=0;
    for(int i=0;i<n;i++)
        p[i]=(struct pollfd){.fd=g_stop.parked[i],.events=POLLIN};
    if(n==0 || poll(p,(nfds_t)n,0)<=0)
        return;
    for(int i=0;i<n;i++) {
        if(p[i].revents)close(g_stop.parked[i]);
        else g_stop.parked[k++]=g_stop.parked[i];
    }
    g_stop.nparked=k;
}
static void *efs_stop_server(void *unused)
{
    (void)unused;
    while(!__atomic_load_n(&g_stop.quit,__ATOMIC_ACQUIRE)) {
        efs_stop_reap();
        struct pollfd p[2]={{.fd=g_stop.listener,.events=POLLIN},{.fd=g_stop.wake[0],.events=POLLIN}};
        if(poll(p,2,-1)<=0 || p[1].revents || !(p[0].revents&POLLIN))
            continue;
        int fd=accept(g_stop.listener,NULL,NULL);
        if(fd<0)
            continue;
        struct timeval timeout={1,0};
        (void)setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout));
        (void)setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof(timeout));
#ifdef SO_NOSIGPIPE
        int on=1;
        (void)setsockopt(fd,SOL_SOCKET,SO_NOSIGPIPE,&on,sizeof(on));
#endif
        char command[16]={0};
        size_t used=0;
        ssize_t n=0;
        while(used<sizeof(command)-1) {
            n=recv(fd,command+used,sizeof(command)-1-used,0);
            if(n<=0)
                break;
            used+=(size_t)n;
            if(memchr(command,'\n',used))
                break;
        }
        n=(ssize_t)used;
        /* HOLD (a start waiting for this process to end): keep the connection open and
         * never write or close it; the kernel closes it when the process exits. It is
         * answered in every phase and takes no lock, so it cannot delay teardown. The
         * socket is 0600: only this mount's owner can park. */
        if(n>0 && strcmp(command,"HOLD\n")==0) {
            efs_stop_reap();
            if(g_stop.nparked<EFS_STOP_PARK) {
                (void)fcntl(fd,F_SETFD,FD_CLOEXEC);
                g_stop.parked[g_stop.nparked++]=fd;
                continue;
            }
            efs_stop_reply(fd,"BUSY\n");
            close(fd);
            continue;
        }
        pthread_mutex_lock(&g_stop.control_mu);
        if(g_stop.detached) {
            efs_stop_reply(fd,"BUSY\n");
        } else if(n>0 && strcmp(command,"RESUME\n")==0) {
            __atomic_store_n(&g_stop.requested,0,__ATOMIC_RELEASE);
            efs_stop_resume();efs_stop_reply(fd,"OK\n");
        } else if(n>0 && (strcmp(command,"DRAIN\n")==0 ||
                          strcmp(command,"FORCE\n")==0)) {
            int force=strcmp(command,"FORCE\n")==0;
            __atomic_store_n(&g_stop.requested,1,__ATOMIC_RELEASE);
            int prepared=efs_stop_prepare(force)==0;
            efs_stop_reply(fd,prepared?"OK\n":"BUSY\n");
            if(prepared && force && efs_stop_exit_callback)
                efs_stop_exit_callback();
        } else if(n>0 && strcmp(command,"SETTINGS\n")==0 && efs_stop_settings_text) {
            char page[8192];
            efs_stop_settings_text(page,sizeof(page));
            efs_stop_reply(fd,page);
        } else
            efs_stop_reply(fd,"INVALID\n");
        pthread_mutex_unlock(&g_stop.control_mu);
        close(fd);
    }
    if(g_stop.prepared) {
        g_stop.prepared=0;
        pthread_rwlock_unlock(&g_stop.gate);
    }
    return NULL;
}
/* Remove the endpoint name only while it still names the socket this process bound:
 * a mount started after our unmount may have bound a new socket at the same path. */
static void efs_stop_unlink_owned(void)
{
    struct stat st;
    if(g_stop.path[0] && lstat(g_stop.path,&st)==0 && S_ISSOCK(st.st_mode) &&
       st.st_dev==g_stop.path_dev && st.st_ino==g_stop.path_ino)
        unlink(g_stop.path);
    g_stop.path[0]=0;
}
/* K535: every refusal of a start, made before anything is mounted: a refused start
 * must never unmount a path it did not mount. The start lock stays held until
 * efs_stop_start() listens, or until the process ends. */
static int efs_stop_claim(const char *mount)
{
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    if(efs_stop_path(mount,addr.sun_path,sizeof(addr.sun_path))) {
        char full[PATH_MAX];
        if(efs_stop_path(mount,full,sizeof(full))==0)
            fprintf(stderr,"efs-fuse: control socket path %s is %zu bytes, the limit is %zu (sun_path); shorten $TMPDIR by %zu bytes\n",
                    full,strlen(full),sizeof(addr.sun_path)-1,strlen(full)-(sizeof(addr.sun_path)-1));
        return -1;
    }
    /* One start per name: the lock is taken before connecting and held until bound or
     * refused (never unlinked; a leftover <name>.lock beside the socket is harmless). */
    char lockpath[sizeof(addr.sun_path)];
    strcpy(lockpath,addr.sun_path);
    strcpy(lockpath+strlen(lockpath)-5,".lock");
    int lockfd=open(lockpath,O_RDWR|O_CREAT|O_CLOEXEC|O_NOFOLLOW,0600);
    if(lockfd<0 || flock(lockfd,LOCK_EX|LOCK_NB)!=0) {
        int err=errno;
        if(lockfd>=0 && err==EWOULDBLOCK)
            fprintf(stderr,"efs-fuse: another efs-fuse is starting on %s (lock %s); retry\n",mount,lockpath);
        else
            fprintf(stderr,"efs-fuse: cannot %s the start lock %s: %s\n",lockfd<0 ? "open" : "take",lockpath,strerror(err));
        if(lockfd>=0)close(lockfd);
        return -1;
    }
    struct stat st;
    if(lstat(addr.sun_path,&st)==0) {
        int probe=efs_stop_socket();
        int active=probe<0 || connect(probe,(struct sockaddr *)&addr,sizeof(addr))==0;
        if(active && probe>=0) {
            /* A process serves the name. After an unmount it is about to end: park on it
             * and wait for the close that its exit brings, bounded by the 1 s control timeout. */
            uint64_t t0=efs_stop_now();
            char reply[16];
            ssize_t n=send(probe,"HOLD\n",5,EFS_STOP_NOSIG)==5 ? recv(probe,reply,sizeof(reply)-1,0) : -1;
            if(n==0 || (n<0 && errno==ECONNRESET)) {
                fprintf(stderr,"efs-fuse: previous efs-fuse on %s ended after %llu ms; taking its control socket\n",
                        mount,(unsigned long long)(efs_stop_now()-t0));
                active=0;
            } else if(n>0) {
                reply[n]=0;
                fprintf(stderr,strncmp(reply,"INVALID",7)==0 ?
                        "efs-fuse: the efs-fuse serving %s (socket %s) is older and cannot be waited for; stop it first\n" :
                        "efs-fuse: too many starts are waiting on the efs-fuse serving %s (socket %s); retry\n",
                        mount,addr.sun_path);
            } else {
                long pid=-1;
#ifdef SO_PEERCRED
                struct ucred cred;socklen_t len=sizeof(cred);
                if(getsockopt(probe,SOL_SOCKET,SO_PEERCRED,&cred,&len)==0)pid=(long)cred.pid;
#endif
                fprintf(stderr,"efs-fuse: control socket %s of pid %ld is still serving after %llu ms; "
                        "the old client was still finishing (or is a lazily unmounted or hung mount); the mount may be retried, or stop that client with efs-fuse --stop first\n",
                        addr.sun_path,pid,(unsigned long long)(efs_stop_now()-t0));
            }
        }
        if(probe>=0)close(probe);
        if(active || !S_ISSOCK(st.st_mode) || st.st_uid!=geteuid()) {
            close(lockfd);return -1;
        }
        if(unlink(addr.sun_path)!=0 && errno!=ENOENT) {close(lockfd);return -1;}
    }
    g_stop.claim=lockfd+1;
    return 0;
}
static int efs_stop_start(const char *mount,int (*drain)(uint64_t,int))
{
    if(!g_stop.claim && efs_stop_claim(mount))
        return -1;
    int lockfd=g_stop.claim-1;
    g_stop.claim=0;
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    struct stat st;
    if(efs_stop_path(mount,addr.sun_path,sizeof(addr.sun_path))) {close(lockfd);return -1;}
    int fd=efs_stop_socket();
    if(fd<0) {close(lockfd);return -1;}
    if(bind(fd,(struct sockaddr *)&addr,sizeof(addr))!=0) {close(fd);close(lockfd);return -1;}
    if(chmod(addr.sun_path,0600)!=0 || listen(fd,4)!=0) {
        close(fd);unlink(addr.sun_path);close(lockfd);return -1;
    }
    close(lockfd); /* bound and listening: the next start finds a live name */
    strcpy(g_stop.path,addr.sun_path);
    if(lstat(addr.sun_path,&st)==0)
        g_stop.path_dev=st.st_dev,g_stop.path_ino=st.st_ino;
    pthread_mutex_lock(&g_stop.status_mu);
    strcpy(g_stop.status,addr.sun_path);
    strcpy(g_stop.status+strlen(g_stop.status)-5,".stop");
    g_stop.status_phase[0]=0;
    pthread_mutex_unlock(&g_stop.status_mu);
    efs_stop_phase("serving",0,0);
    if(pipe(g_stop.wake)!=0) {
        close(fd);unlink(addr.sun_path);return -1;
    }
    (void)fcntl(g_stop.wake[0],F_SETFD,FD_CLOEXEC);(void)fcntl(g_stop.wake[1],F_SETFD,FD_CLOEXEC);
    g_stop.listener=fd;g_stop.drain=drain;g_stop.detached=0;
    __atomic_store_n(&g_stop.quiesce,0,__ATOMIC_RELEASE);
    __atomic_store_n(&g_stop.quit,0,__ATOMIC_RELEASE);
    __atomic_store_n(&g_stop.requested,0,__ATOMIC_RELEASE);
    if(pthread_create(&g_stop.server,NULL,efs_stop_server,NULL)!=0) {
        close(fd);unlink(addr.sun_path);g_stop.listener=-1;
        close(g_stop.wake[0]);close(g_stop.wake[1]);return -1;
    }
    g_stop.started=1;
    return 0;
}
/* Teardown owns client state now. Keep the server reachable, but never
 * run a second drain or resume against state destroy is freeing. */
static inline void efs_stop_detach(void)
{
    if(!g_stop.started)
        return;
    pthread_mutex_lock(&g_stop.control_mu);
    g_stop.detached=1;
    efs_stop_phase("detached",0,0);
    pthread_mutex_unlock(&g_stop.control_mu);
    if(g_stop.worker_started) {
        pthread_join(g_stop.worker,NULL);
        g_stop.worker_started=0;
    }
    /* The FUSE loop has ended: a new mount of this mount point may start now. Free the
     * names it will bind (K425); teardown continues on the open listener. */
    pthread_mutex_lock(&g_stop.status_mu);
    if(!__atomic_load_n(&g_stop.requested,__ATOMIC_ACQUIRE)) {
        unlink(g_stop.status);
        g_stop.status[0]=0;
    }
    pthread_mutex_unlock(&g_stop.status_mu);
    efs_stop_unlink_owned(); /* last: the new mount binds only after this name is free */
    fprintf(stderr,"efs-fuse: pid %ld finishing after unmount; control socket released\n",(long)getpid());
}
static void efs_stop_finish(void)
{
    if(!g_stop.started)
        return;
    __atomic_store_n(&g_stop.quit,1,__ATOMIC_RELEASE);
    (void)!write(g_stop.wake[1],"x",1);
    pthread_join(g_stop.server,NULL);
    close(g_stop.wake[0]);close(g_stop.wake[1]);
    if(g_stop.worker_started) {
        pthread_join(g_stop.worker,NULL);
        g_stop.worker_started=0;
    }
    close(g_stop.listener);efs_stop_unlink_owned();
    g_stop.listener=-1;g_stop.started=0;
}
/* The stop record's last word at process exit: "done" (rc 0) or "failed"
 * with why, kept for the stop tool that requested the stop; with no
 * requester waiting the record is removed, so mounts stopped by unmount or
 * signal leave nothing behind (the verdict is the exit status). */
static void efs_stop_exit(int rc,const char *why)
{
    if(__atomic_load_n(&g_stop.requested,__ATOMIC_ACQUIRE)) {
        efs_stop_status(rc ? "failed" : "done",0,0,rc,why);
        return;
    }
    pthread_mutex_lock(&g_stop.status_mu);
    if(g_stop.status[0])
        unlink(g_stop.status);
    g_stop.status[0]=0; /* later status writes become no-ops */
    pthread_mutex_unlock(&g_stop.status_mu);
}
/* The SETTINGS page of a mounted client into out (NUL-terminated); 0 on success. */
static inline int efs_stop_settings(const char *mount,char *out,size_t size)
{
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    if(efs_stop_path(mount,addr.sun_path,sizeof(addr.sun_path)))
        return 3;
    int fd=efs_stop_socket();
    if(fd<0)
        return 3;
    if(connect(fd,(struct sockaddr *)&addr,sizeof(addr))!=0) {close(fd);return 3;}
    efs_stop_reply(fd,"SETTINGS\n");
    size_t used=0;
    ssize_t part;
    while(used<size-1 && (part=recv(fd,out+used,size-1-used,0))>0)
        used+=(size_t)part;
    close(fd);
    out[used]=0;
    return used>0 && out[0]=='#' ? 0 : 1;
}
/* Return 3 for an unavailable control endpoint; stop must fail closed. */
static int efs_stop_client(const char *mount,const char *command)
{
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    if(efs_stop_path(mount,addr.sun_path,sizeof(addr.sun_path))) {
        fprintf(stderr,"efs-fuse: control socket path for %s does not fit sun_path (check $TMPDIR)\n",mount);
        return 3;
    }
    int fd=efs_stop_socket();
    if(fd<0)
        return 3;
    if(connect(fd,(struct sockaddr *)&addr,sizeof(addr))!=0) {
        fprintf(stderr,"efs-fuse: cannot reach the control socket %s: %s (a mount made with another $TMPDIR has its socket there)\n",
                addr.sun_path,strerror(errno));
        close(fd);return 3;
    }
    efs_stop_reply(fd,command);
    struct pollfd p={.fd=fd,.events=POLLIN};
    char reply[16]={0};
    int ready=poll(&p,1,EFS_STOP_MS+5000);
    size_t used=0;
    while(ready>0 && used<sizeof(reply)-1) {
        ssize_t part=recv(fd,reply+used,sizeof(reply)-1-used,0);
        if(part<=0)
            break;
        used+=(size_t)part;
        if(memchr(reply,'\n',used))
            break;
    }
    ssize_t n=(ssize_t)used;
    close(fd);
    return n>0&&strcmp(reply,"OK\n")==0?0:1;
}
#endif
