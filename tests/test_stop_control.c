#define EFS_STOP_MS 100
#include <pthread.h>
static int test_rdlock(pthread_rwlock_t *gate) __attribute__((unused));
static int test_tryrdlock(pthread_rwlock_t *gate) __attribute__((unused));
static int test_unlock(pthread_rwlock_t *gate);
/* Exercise the same acquisition boundary in both original and corrected code.
 * No production hook: only this translation unit redirects pthread calls. */
#define pthread_rwlock_rdlock test_rdlock
#define pthread_rwlock_tryrdlock test_tryrdlock
#define pthread_rwlock_unlock test_unlock
#include "stop_control.h"
#undef pthread_rwlock_rdlock
#undef pthread_rwlock_tryrdlock
#undef pthread_rwlock_unlock
#include <assert.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/wait.h>
#include "test_tmpdir.h"

struct admission_hook {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int reached, release, attempted, finished, admitted, bodies;
    int error, quiesce_after_acquire, calls, unlocks;
};
static pthread_key_t admission_key;
static int test_lock(pthread_rwlock_t *gate,int nonblocking)
{
    struct admission_hook *h=pthread_getspecific(admission_key);
    if(h) {
        ++h->calls;
        if(h->error)return h->error;
        if(!h->quiesce_after_acquire) {
            pthread_mutex_lock(&h->mu);
            h->reached=1;pthread_cond_broadcast(&h->cv);
            while(!h->release)pthread_cond_wait(&h->cv,&h->mu);
            h->attempted=1;pthread_cond_broadcast(&h->cv);
            pthread_mutex_unlock(&h->mu);
        }
    }
    int rc=nonblocking ? pthread_rwlock_tryrdlock(gate) : pthread_rwlock_rdlock(gate);
    if(h && !rc && h->quiesce_after_acquire)
        __atomic_store_n(&g_stop.quiesce,1,__ATOMIC_RELEASE);
    return rc;
}
static int test_rdlock(pthread_rwlock_t *gate){return test_lock(gate,0);}
static int test_tryrdlock(pthread_rwlock_t *gate){return test_lock(gate,1);}
static int test_unlock(pthread_rwlock_t *gate)
{
    struct admission_hook *h=pthread_getspecific(admission_key);
    if(h)++h->unlocks;
    return pthread_rwlock_unlock(gate);
}
static void hook_init(struct admission_hook *h)
{
    memset(h,0,sizeof(*h));h->admitted=-1;
    assert(!pthread_mutex_init(&h->mu,NULL));
    assert(!pthread_cond_init(&h->cv,NULL));
}
static void hook_destroy(struct admission_hook *h)
{
    assert(!pthread_cond_destroy(&h->cv));assert(!pthread_mutex_destroy(&h->mu));
}
/* Observation bounds belong to the test, not the production stop policy. */
static int await_count(pthread_cond_t *cv,pthread_mutex_t *mu,int *value,int want,long ms)
{
    struct timespec until;assert(!clock_gettime(CLOCK_REALTIME,&until));
    until.tv_sec+=ms/1000;until.tv_nsec+=(ms%1000)*1000000;
    if(until.tv_nsec>=1000000000){++until.tv_sec;until.tv_nsec-=1000000000;}
    int rc=0;
    while(*value<want && !rc)rc=pthread_cond_timedwait(cv,mu,&until);
    return *value>=want;
}
static void *late_callback(void *arg)
{
    struct admission_hook *h=arg;
    assert(!pthread_setspecific(admission_key,h));
    int admitted=efs_stop_mutation_enter();
    if(admitted) {++h->bodies;efs_stop_mutation_leave();}
    pthread_mutex_lock(&h->mu);h->admitted=admitted;h->finished=1;
    pthread_cond_broadcast(&h->cv);pthread_mutex_unlock(&h->mu);
    assert(!pthread_setspecific(admission_key,NULL));
    return NULL;
}
static int late_admission_race(const char *mount)
{
    struct admission_hook h;hook_init(&h);pthread_t callback;
    assert(!pthread_create(&callback,NULL,late_callback,&h));
    pthread_mutex_lock(&h.mu);
    int ready=await_count(&h.cv,&h.mu,&h.reached,1,1000);
    pthread_mutex_unlock(&h.mu);
    int stopped=ready ? efs_stop_client(mount,"DRAIN\n") : 2;
    /* A real read-lock probe checks writer ownership, without reading the
     * server-owned non-atomic prepared flag from this thread. */
    int probe=pthread_rwlock_tryrdlock(&g_stop.gate);
    if(!probe)pthread_rwlock_unlock(&g_stop.gate);
    pthread_mutex_lock(&h.mu);h.release=1;pthread_cond_broadcast(&h.cv);
    int attempted=await_count(&h.cv,&h.mu,&h.attempted,1,1000);
    int finished=attempted && await_count(&h.cv,&h.mu,&h.finished,1,250);
    int refused=finished && !h.admitted && !h.bodies && !h.unlocks;
    pthread_mutex_unlock(&h.mu);
    /* Always release normally before joining, including against the old
     * blocking header. Never cancel a thread or abort with an owned writer. */
    int resumed=efs_stop_client(mount,"RESUME\n");
    assert(!pthread_join(callback,NULL));
    int ok=ready && stopped==0 && probe==EBUSY && attempted && refused && resumed==0;
    printf("late admission: precheck=%d drain=%d writer_held=%d attempted=%d "
           "refused_before_resume=%d body_before_resume=%d graceful_join=1 %s\n",
           ready,stopped,probe==EBUSY,attempted,refused,finished ? h.bodies : 0,ok ? "PASS" : "FAIL");
    hook_destroy(&h);return ok;
}
struct reader_batch {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int entered, release;
};
static void *held_reader(void *arg)
{
    struct reader_batch *b=arg;
    assert(efs_stop_mutation_enter());
    pthread_mutex_lock(&b->mu);++b->entered;pthread_cond_broadcast(&b->cv);
    while(!b->release)pthread_cond_wait(&b->cv,&b->mu);
    pthread_mutex_unlock(&b->mu);efs_stop_mutation_leave();return NULL;
}
static void concurrent_readers(const char *mount)
{
    struct reader_batch b={PTHREAD_MUTEX_INITIALIZER,PTHREAD_COND_INITIALIZER,0,0};
    pthread_t readers[2];
    for(int i=0;i<2;i++)assert(!pthread_create(&readers[i],NULL,held_reader,&b));
    pthread_mutex_lock(&b.mu);int both=await_count(&b.cv,&b.mu,&b.entered,2,1000);
    pthread_mutex_unlock(&b.mu);
    int blocked=efs_stop_client(mount,"DRAIN\n");
    pthread_mutex_lock(&b.mu);b.release=1;pthread_cond_broadcast(&b.cv);
    pthread_mutex_unlock(&b.mu);
    for(int i=0;i<2;i++)assert(!pthread_join(readers[i],NULL));
    assert(both && blocked==1); /* already admitted work fences DRAIN */
    assert(!efs_stop_client(mount,"DRAIN\n"));assert(!efs_stop_mutation_enter());
    assert(!efs_stop_client(mount,"RESUME\n"));
    assert(efs_stop_mutation_enter());efs_stop_mutation_leave();
    assert(!pthread_cond_destroy(&b.cv));assert(!pthread_mutex_destroy(&b.mu));
}
static void acquisition_errors(void)
{
    const int errors[]={EBUSY,EAGAIN,EINVAL,EDEADLK};
    for(unsigned i=0;i<sizeof(errors)/sizeof(errors[0]);i++) {
        struct admission_hook h;hook_init(&h);h.error=errors[i];
        assert(!pthread_setspecific(admission_key,&h));
        int admitted=efs_stop_mutation_enter();
        assert(!pthread_setspecific(admission_key,NULL));
        assert(!admitted && h.calls==1 && !h.unlocks);
        assert(!pthread_rwlock_trywrlock(&g_stop.gate));pthread_rwlock_unlock(&g_stop.gate);
        hook_destroy(&h);
    }
    struct admission_hook h;hook_init(&h);h.quiesce_after_acquire=1;
    assert(!pthread_setspecific(admission_key,&h));
    assert(!efs_stop_mutation_enter());
    assert(!pthread_setspecific(admission_key,NULL));
    assert(h.calls==1 && h.unlocks==1); /* second check releases its owned read lock */
    assert(!pthread_rwlock_trywrlock(&g_stop.gate));pthread_rwlock_unlock(&g_stop.gate);
    __atomic_store_n(&g_stop.quiesce,0,__ATOMIC_RELEASE);hook_destroy(&h);
}
static int mode, released, calls, forced;
static int ended;
static void end_client(void){__atomic_add_fetch(&ended,1,__ATOMIC_RELEASE);}
static int drain(uint64_t deadline,int force)
{
    assert(deadline);
    __atomic_add_fetch(&calls,1,__ATOMIC_RELAXED);
    assert(!efs_stop_mutation_enter());
    if(force) {++forced;return 0;}
    int m=__atomic_load_n(&mode,__ATOMIC_ACQUIRE);
    if(m==2)
        while(!__atomic_load_n(&released,__ATOMIC_ACQUIRE))usleep(1000);
    return m ? -1 : 0;
}
int main(void)
{
    signal(SIGPIPE,SIG_IGN);
    assert(!pthread_key_create(&admission_key,NULL));
    char mount[EFS_TEST_PATH];efs_test_path(mount,sizeof(mount),"efs-control-test-XXXXXX");
    assert(efs_test_mkdtemp(mount));
    char first[108],second[108];
    assert(!efs_stop_path("/tmp/nonexistent/../efs-target/",first,sizeof(first)));
    assert(!efs_stop_path("/tmp/./efs-target",second,sizeof(second)));
    assert(!strcmp(first,second));
    efs_stop_exit_callback=end_client;
    assert(!efs_stop_start(mount,drain));
    struct stat st;assert(!stat(g_stop.path,&st));
    assert((st.st_mode&0777)==0600);
    assert(efs_stop_mutation_enter());efs_stop_mutation_leave();
    if(!late_admission_race(mount)) {
        efs_stop_detach();efs_stop_finish();efs_stop_exit(0,NULL);
        unlink(g_stop.status);rmdir(mount);pthread_key_delete(admission_key);
        return 1;
    }
    concurrent_readers(mount);
    acquisition_errors();
    assert(!efs_stop_client(mount,"DRAIN\n"));
    assert(!efs_stop_mutation_enter());
    assert(!efs_stop_client(mount,"RESUME\n"));
    assert(efs_stop_mutation_enter());efs_stop_mutation_leave();
    __atomic_store_n(&mode,1,__ATOMIC_RELEASE);
    assert(efs_stop_client(mount,"DRAIN\n")==1);
    assert(efs_stop_mutation_enter());efs_stop_mutation_leave();
    __atomic_store_n(&mode,2,__ATOMIC_RELEASE);
    uint64_t before=efs_stop_now();
    assert(efs_stop_client(mount,"DRAIN\n")==1);
    assert(efs_stop_now()-before<500); /* caller is not tied to accepted job */
    int saved=__atomic_load_n(&calls,__ATOMIC_RELAXED);
    assert(efs_stop_client(mount,"DRAIN\n")==1);
    assert(efs_stop_client(mount,"FORCE\n")==1); /* live callback still owns state */
    assert(saved==__atomic_load_n(&calls,__ATOMIC_RELAXED));
    assert(efs_stop_mutation_enter());efs_stop_mutation_leave();
    __atomic_store_n(&released,1,__ATOMIC_RELEASE);
    while(!__atomic_load_n(&g_stop.done,__ATOMIC_ACQUIRE))usleep(1000);
    __atomic_store_n(&mode,0,__ATOMIC_RELEASE);
    assert(!efs_stop_client(mount,"DRAIN\n"));
    assert(!efs_stop_client(mount,"RESUME\n"));
    assert(!__atomic_load_n(&ended,__ATOMIC_ACQUIRE)); /* DRAIN never ends the client */
    assert(!efs_stop_client(mount,"FORCE\n"));assert(forced==1);
    while(!__atomic_load_n(&ended,__ATOMIC_ACQUIRE))usleep(1000); /* K431: answered OK, then the client ends itself, once */
    assert(__atomic_load_n(&ended,__ATOMIC_ACQUIRE)==1);
    assert(!efs_stop_mutation_enter());
    assert(!efs_stop_client(mount,"RESUME\n"));
    /* Returning the FUSE callback does not finish a parked admission. */
    assert(efs_stop_mutation_enter());
    efs_stop_pending_open(1);
    efs_stop_mutation_leave();
    saved=__atomic_load_n(&calls,__ATOMIC_RELAXED);
    assert(efs_stop_client(mount,"DRAIN\n")==1);
    assert(efs_stop_client(mount,"FORCE\n")==1);
    assert(saved==__atomic_load_n(&calls,__ATOMIC_RELAXED));
    efs_stop_pending_open(0);
    /* Existing mutation cannot be detached underneath its owned work. */
    assert(efs_stop_mutation_enter());
    assert(efs_stop_client(mount,"DRAIN\n")==1);
    efs_stop_mutation_leave();
    assert(!efs_stop_client(mount,"DRAIN\n"));
    efs_stop_detach();
    saved=__atomic_load_n(&calls,__ATOMIC_RELAXED);
    assert(access(g_stop.path,F_OK)!=0); /* K425: the name is free once the loop has ended */
    assert(efs_stop_client(mount,"DRAIN\n")==3);
    assert(efs_stop_client(mount,"FORCE\n")==3);
    assert(efs_stop_client(mount,"RESUME\n")==3);
    assert(saved==__atomic_load_n(&calls,__ATOMIC_RELAXED));
    efs_stop_finish();
    assert(access(g_stop.path,F_OK)!=0);
    assert(efs_stop_client(mount,"DRAIN\n")==3);
    /* DI: a stop tool asked (DRAIN above), so the verdict stays for it. */
    char record[sizeof(g_stop.status)];strcpy(record,g_stop.status);
    efs_stop_exit(0,NULL);
    FILE *f=fopen(record,"r");assert(f);char line[256];assert(fgets(line,sizeof(line),f));fclose(f);
    assert(strstr(line,"phase=done") && strstr(line,"rc=0"));
    assert(!unlink(record));
    /* Nobody asked (unmount or signal): .sock and .stop both go at exit. */
    for(int rc=0;rc<2;rc++) {
        assert(!efs_stop_start(mount,drain));
        assert(!access(record,F_OK) && !access(g_stop.path,F_OK));
        efs_stop_detach();
        assert(efs_stop_client(mount,"DRAIN\n")==3);
        assert(efs_stop_client(mount,"FORCE\n")==3);
        assert(!__atomic_load_n(&g_stop.requested,__ATOMIC_ACQUIRE));
        efs_stop_finish();
        efs_stop_exit(rc,rc ? "unclean" : NULL);
        assert(access(record,F_OK)!=0 && access(g_stop.path,F_OK)!=0);
    }
    /* K425: a mount started after our unmount owns the name; our finish must not remove it. */
    assert(!efs_stop_start(mount,drain));
    char name[sizeof(g_stop.path)];strcpy(name,g_stop.path);
    efs_stop_detach();
    assert(access(name,F_OK)!=0);
    struct sockaddr_un later={.sun_family=AF_UNIX};
    strcpy(later.sun_path,name);
    int fresh=socket(AF_UNIX,SOCK_STREAM,0);
    assert(fresh>=0 && !bind(fresh,(struct sockaddr *)&later,sizeof(later)) && !listen(fresh,1));
    struct stat nb,na;assert(!lstat(name,&nb));
    efs_stop_finish();efs_stop_exit(0,NULL);
    assert(!lstat(name,&na) && nb.st_ino==na.st_ino);
    close(fresh);unlink(name);
    /* K425 O3: HOLD parks a connection (no reply, nothing closed) up to the cap; the
     * fifth is refused at once; a hung-up waiter is reaped before the count; finish
     * does not wait for parked connections and leaves them open. */
    assert(!efs_stop_start(mount,drain));
    struct sockaddr_un sa={.sun_family=AF_UNIX};strcpy(sa.sun_path,g_stop.path);
    char lockname[sizeof(sa.sun_path)];strcpy(lockname,sa.sun_path);strcpy(lockname+strlen(lockname)-5,".lock");
    int held[EFS_STOP_PARK+1];
    for(int i=0;i<EFS_STOP_PARK;i++) {
        held[i]=socket(AF_UNIX,SOCK_STREAM,0);
        assert(held[i]>=0 && !connect(held[i],(struct sockaddr *)&sa,sizeof(sa)) && send(held[i],"HOLD\n",5,0)==5);
    }
    int extra=socket(AF_UNIX,SOCK_STREAM,0);
    assert(!connect(extra,(struct sockaddr *)&sa,sizeof(sa)) && send(extra,"HOLD\n",5,0)==5);
    char buf[16]={0};assert(recv(extra,buf,sizeof(buf)-1,0)>0 && !strcmp(buf,"BUSY\n"));
    close(extra);
    for(int i=0;i<EFS_STOP_PARK;i++) {struct pollfd q={.fd=held[i],.events=POLLIN};assert(poll(&q,1,50)==0);}
    close(held[0]);
    extra=socket(AF_UNIX,SOCK_STREAM,0);
    assert(!connect(extra,(struct sockaddr *)&sa,sizeof(sa)) && send(extra,"HOLD\n",5,0)==5);
    {struct pollfd q={.fd=extra,.events=POLLIN};assert(poll(&q,1,200)==0);}
    /* a start against a serving name waits out the 1 s bound, refuses, and leaves it serving */
    {int lk=open(lockname,O_RDWR|O_CREAT,0600);assert(lk>=0 && !flock(lk,LOCK_EX));
     char said[512]=""; fflush(stderr); int keep=dup(2); FILE *cap=tmpfile(); assert(cap && keep>=0 && dup2(fileno(cap),2)>=0);
     assert(efs_stop_start(mount,drain)==-1); /* another start holds the lock: refused at once */
     fflush(stderr); dup2(keep,2); close(keep); rewind(cap); assert(fgets(said,sizeof(said),cap)); fclose(cap);
     assert(strstr(said,"another efs-fuse is starting"));
     close(lk);}
    /* a lock that cannot be opened says why (strerror), not "starting": the lock path is a directory */
    {char said[512]=""; unlink(lockname); assert(!mkdir(lockname,0700)); fflush(stderr); int keep=dup(2); FILE *cap=tmpfile();
     assert(cap && keep>=0 && dup2(fileno(cap),2)>=0);
     assert(efs_stop_start(mount,drain)==-1);
     fflush(stderr); dup2(keep,2); close(keep); rewind(cap); assert(fgets(said,sizeof(said),cap)); fclose(cap);
     assert(!strstr(said,"starting") && strstr(said,"cannot open the start lock") && strstr(said,strerror(EISDIR)));
     assert(!rmdir(lockname));}
    /* --stop without the mount's $TMPDIR: the message names the socket path it tried, rc 3 */
    {char said[512]="",other[PATH_MAX]; snprintf(other,sizeof(other),"%s-other",mount);
     char want[sizeof(((struct sockaddr_un *)0)->sun_path)]; assert(!efs_stop_path(other,want,sizeof(want)));
     fflush(stderr); int keep=dup(2); FILE *cap=tmpfile(); assert(cap && keep>=0 && dup2(fileno(cap),2)>=0);
     assert(efs_stop_client(other,"DRAIN\n")==3);
     fflush(stderr); dup2(keep,2); close(keep); rewind(cap); assert(fgets(said,sizeof(said),cap)); fclose(cap);
     assert(strstr(said,want) && strstr(said,"cannot reach the control socket"));}
    efs_stop_detach();efs_stop_finish();efs_stop_exit(0,NULL);
    for(int i=1;i<EFS_STOP_PARK;i++) {struct pollfd q={.fd=held[i],.events=POLLIN};assert(poll(&q,1,50)==0);close(held[i]);}
    close(extra);
    rmdir(mount);
    /* K535: a start ended by a signal between the claim and the listen leaves a path
     * on which the next start succeeds; while it lives, the next one is refused. */
    {char m[PATH_MAX];snprintf(m,sizeof(m),"%s-killed",mount);int ready[2],status;char c;
     assert(!pipe(ready));
     pid_t held_by=fork();assert(held_by>=0);
     if(!held_by) {if(efs_stop_claim(m) || write(ready[1],"x",1)!=1)_exit(1); for(;;)pause();}
     assert(read(ready[0],&c,1)==1);
     assert(efs_stop_claim(m)==-1);
     assert(!kill(held_by,SIGKILL) && waitpid(held_by,&status,0)==held_by);
     pid_t next=fork();assert(next>=0);
     if(!next) {if(efs_stop_start(m,drain))_exit(1); efs_stop_finish();_exit(0);}
     assert(waitpid(next,&status,0)==next && WIFEXITED(status) && !WEXITSTATUS(status));
     close(ready[0]);close(ready[1]);}
    /* Path derivation: $TMPDIR (trailing '/' dropped), else /tmp; an
     * endpoint that does not fit sun_path is refused, never truncated. */
    char path[108],want[160];
    setenv("TMPDIR","/var/efs-di-tmp//",1);
    assert(efs_tmp_path(path,sizeof(path),"x-%d",7)==(int)strlen("/var/efs-di-tmp/x-7"));
    assert(!strcmp(path,"/var/efs-di-tmp/x-7"));
    assert(!efs_stop_path("/mnt/efs",path,sizeof(path)));
    assert(!strncmp(path,"/var/efs-di-tmp/efs-control-",28) && strstr(path,".sock"));
    snprintf(want,sizeof(want),"%s",path);
    for(int unset=0;unset<2;unset++) { /* empty, then unset: /tmp */
        if(unset)unsetenv("TMPDIR"); else setenv("TMPDIR","",1);
        assert(!strcmp(efs_tmpdir(),"/tmp"));
        assert(!efs_stop_path("/mnt/efs",path,sizeof(path)));
        assert(!strncmp(path,"/tmp/",5) && !strcmp(path+5,want+16));
    }
    char longdir[120];memset(longdir,'d',sizeof(longdir)-1);longdir[0]='/';longdir[sizeof(longdir)-1]=0;
    setenv("TMPDIR",longdir,1);
    assert(efs_stop_path("/mnt/efs",path,sizeof(path))==-1);
    assert(!pthread_key_delete(admission_key));
    puts("stop control: late admission refusal, concurrent readers, acquisition errors, clean drain, live-job timeout, mutation gate, force, cleanup, exit record and TMPDIR path PASS");
}
