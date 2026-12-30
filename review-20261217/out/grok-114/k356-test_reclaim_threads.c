/* K356: removal threads follow the number of storage roots, and one removed
 * file is divided among storage roots. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>

static pthread_mutex_t obs_mu=PTHREAD_MUTEX_INITIALIZER;
static int counting_threads,counting_unlinks;
static unsigned deleter_threads,remove_threads;
static pthread_t removing[64];

static int k356_create(pthread_t *t,const pthread_attr_t *a,void *(*fn)(void *),void *arg);
static int k356_unlink(const char *p);
#define EFS_BENCH_BUILD
#define unlink k356_unlink
#define pthread_create k356_create
#include "../src/server/store.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"
#undef unlink
#undef pthread_create

static int k356_create(pthread_t *t,const pthread_attr_t *a,void *(*fn)(void *),void *arg)
{
 if(counting_threads&&fn==deleter_main){
   pthread_mutex_lock(&obs_mu);deleter_threads++;pthread_mutex_unlock(&obs_mu);
 }
 return pthread_create(t,a,fn,arg);
}
static int k356_unlink(const char *p)
{
 int rc=unlink(p),saved=errno;
 pthread_mutex_lock(&obs_mu);
 if(!rc&&counting_unlinks&&strstr(p,"/data/exports/")){
   pthread_t me=pthread_self();unsigned i;
   for(i=0;i<remove_threads;i++)if(pthread_equal(removing[i],me))break;
   if(i==remove_threads&&remove_threads<64)removing[remove_threads++]=me;
 }
 pthread_mutex_unlock(&obs_mu);
 errno=saved;return rc;
}
void server_raft_host_expiry_status(struct efs_expiry_status *out){memset(out,0,sizeof(*out));}
int64_t server_raft_host_ledger_count(unsigned gi,int kind){(void)gi;(void)kind;return -1;}
int server_raft_host_active(void){return 0;}
int server_raft_host_store_failed(void){return 0;}
int server_raft_host_inode_reaped(efs_ino_t ino,int *dead){(void)ino;*dead=0;return EFS_ERR_NOT_PRIMARY;}
void server_raft_host_inodes_reaped(const efs_ino_t *ino,uint32_t n,int *rc,uint8_t *dead)
{for(uint32_t i=0;i<n;i++){int d=0;rc[i]=server_raft_host_inode_reaped(ino[i],&d);dead[i]=d!=0;}}



static int run_case(uint32_t n)
{
 static struct efsd_server s={.id=1,.node_count=1,.nwriters=2};
 char dirs[14][EFS_TEST_PATH];
 pthread_mutex_init(&s.lock,NULL);s.nodes[0].id=1;
 for(uint32_t r=0;r<n;r++){
   efs_test_path(dirs[r],sizeof(dirs[r]),"efs-k356-XXXXXX");
   assert(efs_test_mkdtemp(dirs[r]));strcpy(s.storage_paths[r],dirs[r]);
 }
 strcpy(s.storage_path,s.storage_paths[0]);s.storage_path_count=n;
 struct efs_export ex={.id=1,.chunk_size=EFS_DEFAULT_CHUNK_SIZE};
 uint8_t *body;assert(!posix_memalign((void**)&body,4096,EFS_FRAGMENT_SIZE));
 memset(body,0x62,EFS_FRAGMENT_SIZE);uint8_t sum[EFS_SUM_SIZE];efs_sum(body,EFS_FRAGMENT_SIZE,sum);
 const unsigned chunks=28;
 for(unsigned c=0;c<chunks;c++){
   efs_tls_chunk_gen=100;efs_tls_write_root=(int)(c%n);efs_tls_path_hint=EFS_PATH_HINT_SKIP;
   assert(server_write_fragment_with_sum_sync(&s,&ex,50000,c,0,body,EFS_FRAGMENT_SIZE,sum)==EFS_OK);
 }
 counting_threads=1;
 assert(server_reclaim_init(&s)==EFS_OK);
 counting_threads=0;
 pthread_mutex_lock(&obs_mu);counting_unlinks=1;pthread_mutex_unlock(&obs_mu);
 struct efs_reclaim_item it={.export_id=1,.ino=50000,.generation=7};int32_t rc=-1;
 assert(server_reclaim_accept(&s,&it,1,&rc)==EFS_OK&&rc==EFS_OK);
 int done=0;
 for(unsigned i=0;i<1000;i++){
   struct efs_reclaim_status st;server_reclaim_status(&s,&st);
   if(st.deleted>=1){done=1;break;}
   struct timespec ts={0,10000000};nanosleep(&ts,NULL);
 }
 server_reclaim_shutdown(&s);
 unsigned left=0;
 for(unsigned c=0;c<chunks;c++)for(uint32_t r=0;r<n;r++){
   char p[8192];efs_tls_chunk_gen=100;
   fragment_path_at(&s,r,&ex,50000,c,0,p,sizeof(p));
   if(!access(p,F_OK))left++;
 }
 unsigned want=n>4?n:4;
 int fail=!done||left||deleter_threads<want||(n>1&&remove_threads<2)||(n==1&&remove_threads!=1);
 printf("K356 %s drives=%u deleter_threads=%u threads_removing_one_file=%u remaining=%u completed=%d\n",
        fail?"FAIL":"PASS",n,deleter_threads,remove_threads,left,done);
 free(body);return fail?1:0;
}
int main(void)
{
 const uint32_t counts[]={1,4,14};int fails=0;
 for(unsigned i=0;i<3;i++){
   fflush(stdout);
   pid_t p=fork();assert(p>=0);
   if(!p){int rc=run_case(counts[i]);fflush(stdout);_exit(rc);}
   int st;assert(waitpid(p,&st,0)==p);
   if(!WIFEXITED(st)||WEXITSTATUS(st))fails++;
 }
 return fails?1:0;
}
