/* Isolated diagnostic only: add 16ms BEFORE each real durability syscall.
 * Never suppress a syscall or alter its result. Loaded only into owned daemons.
 * This models an older VM observation; it is not a measurement of today's VMs.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
static int (*real_fsync)(int),(*real_fdatasync)(int);
static uint64_t sync_calls,data_calls,sleep_ns,real_ns,errors;
static uint64_t now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
__attribute__((constructor)) static void init(void){
 real_fsync=dlsym(RTLD_NEXT,"fsync");real_fdatasync=dlsym(RTLD_NEXT,"fdatasync");
 if(!real_fsync||!real_fdatasync)_exit(126);
}
static int invoke(int fd,int data){
 uint64_t t=now();struct timespec rem={0,16000000};
 while(nanosleep(&rem,&rem)&&errno==EINTR){}
 uint64_t b=now();__atomic_fetch_add(&sleep_ns,b-t,__ATOMIC_RELAXED);
 int rc=data?real_fdatasync(fd):real_fsync(fd),saved=errno;
 __atomic_fetch_add(&real_ns,now()-b,__ATOMIC_RELAXED);
 __atomic_fetch_add(data?&data_calls:&sync_calls,1,__ATOMIC_RELAXED);
 if(rc)__atomic_fetch_add(&errors,1,__ATOMIC_RELAXED);
 errno=saved;return rc;
}
int fsync(int fd){return invoke(fd,0);}
int fdatasync(int fd){return invoke(fd,1);}
__attribute__((destructor)) static void finish(void){
 char path[256];snprintf(path,sizeof(path),"/home/erbmi1/efs-artifacts/four-timeouts-20261122/sync-delay-%ld.json",(long)getpid());
 FILE *f=fopen(path,"wx");if(!f)return;
 fprintf(f,"{\"pid\":%ld,\"fsync\":%llu,\"fdatasync\":%llu,\"added_sleep_ns\":%llu,\"real_syscall_ns\":%llu,\"errors\":%llu}\n",(long)getpid(),(unsigned long long)sync_calls,(unsigned long long)data_calls,(unsigned long long)sleep_ns,(unsigned long long)real_ns,(unsigned long long)errors);fclose(f);
}
