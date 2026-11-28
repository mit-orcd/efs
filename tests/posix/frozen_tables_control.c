#define _GNU_SOURCE
#include <pthread.h>
#include <sched.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <signal.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdatomic.h>
#include <errno.h>
#include <sys/wait.h>
static _Atomic int ready;
static pid_t tids[2];
static int error;
static char child_stack[65536];
static int outside(void *arg) { (void)arg; for (;;) pause(); return 0; }
static void detach(int sig) { (void)sig; if (unshare(CLONE_FILES)) _exit(90); }
static void *thread(void *arg) {
    long i=(long)arg;
    tids[i]=(pid_t)syscall(SYS_gettid);
    if (i && unshare(CLONE_FILES)) error=errno;
    atomic_fetch_add(&ready,1);
    for (;;) pause();
    return NULL;
}
int main(int argc,char **argv) {
    if (argc!=2 || open(argv[1],O_CREAT|O_EXCL|O_RDWR,0600)<0) return 1;
    signal(SIGUSR1,detach);
    pid_t live=clone(outside,child_stack+sizeof(child_stack),CLONE_FILES|SIGCHLD,NULL);
    if(live<0)return 3;
    pthread_t a,b;
    if(pthread_create(&a,NULL,thread,(void*)0) || pthread_create(&b,NULL,thread,(void*)1))return 2;
    while(atomic_load(&ready)!=2) usleep(1000);
    printf("%d %d %d %d %d\n",getpid(),tids[0],tids[1],live,error);fflush(stdout);
    raise(SIGSTOP);
    if(waitpid(live,NULL,0)!=live)return 4;
    raise(SIGSTOP);
    for (;;) pause();
}
