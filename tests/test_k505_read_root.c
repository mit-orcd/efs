/* K505: a read whose cached location is absent finds a displaced fragment
 * without opening one storage root after another. */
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

static int counting;
static unsigned opens, dirs;
static int k505_open(const char *p,int f,...)
{
 mode_t m=0;
 if(f&O_CREAT){va_list a;va_start(a,f);m=(mode_t)va_arg(a,int);va_end(a);}
 if(counting&&(f&O_DIRECT))opens++;
 return open(p,f,m);
}
static int k505_rmdir(const char *p)
{
 if(counting)dirs++;
 return rmdir(p);
}
#define EFS_BENCH_BUILD
#define open k505_open
#define rmdir k505_rmdir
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


static unsigned read_one(struct efsd_server *s,struct efs_export *ex,efs_ino_t ino,uint8_t *got,const uint8_t *want,int expect,int *fails)
{
 uint8_t sum[EFS_SUM_SIZE];uint32_t len=EFS_FRAGMENT_SIZE;int ok=0;
 efs_tls_chunk_gen=100;
 opens=0;counting=1;
 int rc=server_read_fragment_with_sum(s,ex,ino,0,0,got,&len,sum,&ok);
 counting=0;
 if(rc!=expect || (rc==EFS_OK && (!ok || len!=EFS_FRAGMENT_SIZE || memcmp(got,want,len)))){
  printf("K505 FAIL read rc=%d expected=%d\n",rc,expect);(*fails)++;
 }
 return opens;
}

int main(void)
{
 static struct efsd_server s={.id=1,.node_count=1,.nwriters=2};
 const uint32_t counts[]={1,4,14};
 pthread_mutex_init(&s.lock,NULL);s.nodes[0].id=1;
 for(int r=0;r<14;r++){
  char d[EFS_TEST_PATH];efs_test_path(d,sizeof(d),"efs-k505-XXXXXX");
  assert(efs_test_mkdtemp(d));strcpy(s.storage_paths[r],d);
 }
 strcpy(s.storage_path,s.storage_paths[0]);
 struct efs_export ex={.id=1,.chunk_size=EFS_DEFAULT_CHUNK_SIZE};
 uint8_t *body,*got;
 assert(!posix_memalign((void**)&body,4096,EFS_FRAGMENT_SIZE));
 assert(!posix_memalign((void**)&got,4096,EFS_FRAGMENT_SIZE));
 memset(body,0x61,EFS_FRAGMENT_SIZE);
 uint8_t sum[EFS_SUM_SIZE];efs_sum(body,EFS_FRAGMENT_SIZE,sum);
 int fails=0;unsigned reached=0;efs_ino_t ino=40000;
 for(unsigned c=0;c<3;c++){
  uint32_t n=counts[c];s.storage_path_count=n;
  for(uint32_t r=0;r<n;r++){
   ino+=4096;
   /* Choose a root other than home whenever there is another root. */
   uint32_t home=path_spread_hash(&s,ino,0,0)%n;
   uint32_t root=r==home?(r+1)%n:r;
   efs_tls_chunk_gen=100;efs_tls_write_root=(int)root;efs_tls_path_hint=EFS_PATH_HINT_SKIP;
   assert(server_write_fragment_with_sum_sync(&s,&ex,ino,0,0,body,EFS_FRAGMENT_SIZE,sum)==EFS_OK);
   memset(frag_loc_cache,0,sizeof(frag_loc_cache));
   unsigned cold=read_one(&s,&ex,ino,got,body,EFS_OK,&fails);
   unsigned warm=read_one(&s,&ex,ino,got,body,EFS_OK,&fails);
   if(cold>3 || warm!=1){
    printf("K505 FAIL drives=%u root=%u cold_opens=%u cached_opens=%u\n",n,root,cold,warm);fails++;
   }
   assert(server_gc_superseded_delete(&s,1,ino,0,0,100,sum,0)==EFS_OK);
   memset(frag_loc_cache,0,sizeof(frag_loc_cache));
   (void)read_one(&s,&ex,ino,got,body,EFS_ERR_NOT_FOUND,&fails);
   reached++;
  }
 }
 free(body);free(got);
 if(reached!=19){printf("K505 incomplete: %u of 19 cases\n",reached);return 1;}
 printf("K505 %s\n",fails?"FAIL":"PASS");
 return fails?1:0;
}
