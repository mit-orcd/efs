/* K355: removing a superseded fragment looks only where that fragment is.
 * The old generation disappears; the newer generation still reads back. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/wait.h>

static int counting;
static unsigned opens, dirs;
static int k355_open(const char *p,int f,...)
{
 mode_t m=0;
 if(f&O_CREAT){va_list a;va_start(a,f);m=(mode_t)va_arg(a,int);va_end(a);}
 if(counting&&(f&O_DIRECT))opens++;
 return open(p,f,m);
}
static int k355_rmdir(const char *p)
{
 if(counting)dirs++;
 return rmdir(p);
}
#define EFS_BENCH_BUILD
#define open k355_open
#define rmdir k355_rmdir
#include "../src/server/store.c"
#include "../src/server/cluster_nodes.c"
#include "../src/server/meta_nodes.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"
#undef open
#undef rmdir
void server_raft_host_expiry_status(struct efs_expiry_status *out){memset(out,0,sizeof(*out));}
int64_t server_raft_host_ledger_count(unsigned gi,int kind){(void)gi;(void)kind;return -1;}
int server_raft_host_active(void){return 0;}
int server_raft_host_store_failed(void){return 0;}
int server_raft_host_inode_reaped(efs_ino_t ino,int *dead){(void)ino;*dead=0;return EFS_ERR_NOT_PRIMARY;}
void server_raft_host_inodes_reaped(const efs_ino_t *ino,uint32_t n,int *rc,uint8_t *dead)
{for(uint32_t i=0;i<n;i++){int d=0;rc[i]=server_raft_host_inode_reaped(ino[i],&d);dead[i]=d!=0;}}

static void put(struct efsd_server *s,struct efs_export *ex,efs_ino_t ino,uint64_t gen,uint32_t root,uint8_t *body,const uint8_t *sum)
{
 efs_tls_chunk_gen=gen;efs_tls_write_root=(int)root;efs_tls_path_hint=EFS_PATH_HINT_SKIP;
 assert(server_write_fragment_with_sum_sync(s,ex,ino,0,0,body,EFS_FRAGMENT_SIZE,sum)==EFS_OK);
}

int main(void)
{
 static struct efsd_server s={.id=1,.node_count=1,.nwriters=2};
 const uint32_t counts[]={1,4,14};
 pthread_mutex_init(&s.lock,NULL);s.nodes[0].id=1;
 for(int r=0;r<14;r++){
  char d[EFS_TEST_PATH];efs_test_path(d,sizeof(d),"efs-k355-XXXXXX");
  assert(efs_test_mkdtemp(d));strcpy(s.storage_paths[r],d);
 }
 strcpy(s.storage_path,s.storage_paths[0]);
 struct efs_export ex={.id=1,.chunk_size=EFS_DEFAULT_CHUNK_SIZE};
 uint8_t *old,*fresh,*got;
 assert(!posix_memalign((void**)&old,4096,EFS_FRAGMENT_SIZE));
 assert(!posix_memalign((void**)&fresh,4096,EFS_FRAGMENT_SIZE));
 assert(!posix_memalign((void**)&got,4096,EFS_FRAGMENT_SIZE));
 memset(old,0x61,EFS_FRAGMENT_SIZE);memset(fresh,0x62,EFS_FRAGMENT_SIZE);
 uint8_t so[EFS_SUM_SIZE],sf[EFS_SUM_SIZE],sum[EFS_SUM_SIZE];
 efs_sum(old,EFS_FRAGMENT_SIZE,so);efs_sum(fresh,EFS_FRAGMENT_SIZE,sf);
 int fails=0;unsigned reached=0;efs_ino_t ino=20000;

 /* A separate process writes two copies and an unrelated survivor.
  * The restart has no writer hints. Both copies count in the inventory. */
 s.storage_path_count=2;
 pid_t child=fork();
 assert(child>=0);
 if(!child){
  put(&s,&ex,11001,112,0,old,so);
  put(&s,&ex,11001,112,1,old,so);
  put(&s,&ex,11002,113,0,fresh,sf);
  _exit(0);
 }
 int status;
 assert(waitpid(child,&status,0)==child && WIFEXITED(status) && !WEXITSTATUS(status));
 s.nodes[0].used=server_compute_local_usage(&s);
 assert(s.nodes[0].used==3*EFS_FRAGMENT_SIZE);
 for(int pass=0;pass<2;pass++){
  efs_tls_chunk_gen=112;
  assert(!server_delete_fragment_if_sum(&s,&ex,11001,0,0,so));
  assert(s.nodes[0].used==EFS_FRAGMENT_SIZE && s.gc_removed_fragments==2);
  for(unsigned r=0;r<2;r++){
   char p[8192];fragment_path_at(&s,r,&ex,11001,0,0,p,sizeof(p));
   assert(access(p,F_OK)<0 && errno==ENOENT);
  }
 }
 assert(server_compute_local_usage(&s)==EFS_FRAGMENT_SIZE);
 puts("K355 duplicate restart: removed both, retry preserved unrelated charge PASS");

 for(unsigned c=0;c<3;c++){
  uint32_t n=counts[c];s.storage_path_count=n;
  /* A complete inventory permits a fast delete of a known single copy. */
  assert(server_compute_local_usage(&s)!=UINT64_MAX);
  /* 0: cached at home; 1: cold at home; 2: cached away from home;
   * 3: cold away from home, which may need the fallback scan. */
  for(int mode=0;mode<4;mode++)for(int durability=0;durability<2;durability++){
   ino+=4096;
   uint32_t home=path_spread_hash(&s,ino,0,0)%n;
   uint32_t root=mode>=2?(n-1==home?0:n-1):home;
   put(&s,&ex,ino,100,root,old,so);
   int replace=durability==0;
   uint32_t other=(root+1)%n;
   if(replace){
    put(&s,&ex,ino,101,other,fresh,sf);
    frag_loc_note(1,ino,0,0,100,root);
   }
   if(mode==1||mode==3)memset(frag_loc_cache,0,sizeof(frag_loc_cache));
   opens=dirs=0;counting=1;
   int rc=server_gc_superseded_delete(&s,1,ino,0,0,100,so,durability);
   counting=0;
   if(rc!=EFS_OK){printf("K355 FAIL drives=%u mode=%d delete rc=%d\n",n,mode,rc);fails++;continue;}
   int remaining=0;
   for(uint32_t r=0;r<n;r++){
    char p[8192];efs_tls_chunk_gen=100;
    fragment_path_at(&s,r,&ex,ino,0,0,p,sizeof(p));
    if(!access(p,F_OK))remaining++;
   }
   if(remaining){printf("K355 FAIL drives=%u mode=%d: %d old fragments remain\n",n,mode,remaining);fails++;}
   if(replace){
    uint32_t len=EFS_FRAGMENT_SIZE;int ok=0;efs_tls_chunk_gen=101;
    rc=server_read_fragment_with_sum(&s,&ex,ino,0,0,got,&len,sum,&ok);
    if(rc||len!=EFS_FRAGMENT_SIZE||memcmp(got,fresh,len)){printf("K355 FAIL newer generation rc=%d\n",rc);fails++;}
   }
   printf("K355 drives=%u mode=%d durable=%d fragment_opens=%u directory_removals=%u\n",n,mode,durability,opens,dirs);
   if(mode<3&&(opens!=1||dirs>8)){
    printf("K355 FAIL drives=%u mode=%d: removal looked beyond the fragment's root\n",n,mode);
    fails++;
   }
   if(server_gc_superseded_delete(&s,1,ino,0,0,100,so,durability)!=EFS_OK){
    printf("K355 FAIL repeated removal of an absent fragment\n");fails++;
   }
   reached++;
  }
 }
 free(old);free(fresh);free(got);
 if(reached!=24){printf("K355 NOTRUN or incomplete: %u of 24 cases\n",reached);return 1;}
 printf("K355 %s\n",fails?"FAIL":"PASS");
 return fails?1:0;
}
