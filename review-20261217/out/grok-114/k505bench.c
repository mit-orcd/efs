/* Real fragment files, two roots, stored-format changes and syscall failures. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <unistd.h>
#include <sys/stat.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <stdint.h>
static int k_active;
static unsigned long k_hit, k_miss, k_dirmiss;
static uint64_t k_hit_ns, k_miss_ns, k_dirmiss_ns;
static uint64_t k_now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;}
static int k_rmdir(const char *p){if(!k_active)return rmdir(p);uint64_t a=k_now();int r=rmdir(p),e=errno;uint64_t b=k_now();if(r&&e==ENOENT){k_dirmiss++;k_dirmiss_ns+=b-a;}errno=e;return r;}
static int fault;
/* K267: ENOENT answers to fragment read opens, and a root that cannot be read. */
static int probe_misses;
static const char *bad_root;
static int aligned_allocs;
static int gc_memalign(void **p,size_t a,size_t n){__atomic_fetch_add(&aligned_allocs,1,__ATOMIC_RELAXED);return posix_memalign(p,a,n);}
static int gc_fsync(int fd){if(fault==5){errno=EIO;return -1;}return fsync(fd);}
static int gc_syncfs(int fd){if(fault==5){errno=EIO;return -1;}return syncfs(fd);}
static int gc_open(const char *p,int f,...){int m=0;if(f&O_CREAT){va_list a;va_start(a,f);m=va_arg(a,int);va_end(a);}if(!k_active||!(f&O_DIRECT))return open(p,f,m);uint64_t a=k_now();int fd=open(p,f,m),e=errno;uint64_t b=k_now();if(fd<0){k_miss++;k_miss_ns+=b-a;}else{k_hit++;k_hit_ns+=b-a;}errno=e;return fd;}
static ssize_t gc_pread(int f,void*b,size_t n,off_t o){if(fault==2){errno=EIO;return -1;}if(fault==3)return 1;return pread(f,b,n,o);}
static int gc_unlink(const char*p){if(fault==4){errno=EACCES;return -1;}return unlink(p);}
#define EFS_BENCH_BUILD
#define posix_memalign gc_memalign
#define open gc_open
#define pread gc_pread
#define unlink gc_unlink
#define fsync gc_fsync
#define syncfs gc_syncfs
#define rmdir k_rmdir
#include "../src/server/store.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"
#undef rmdir
#undef open
#undef pread
#undef unlink
#undef fsync
#undef syncfs
#undef posix_memalign
/* No Raft host exists in this physical-store fixture. */
void server_raft_host_expiry_status(struct efs_expiry_status *out){memset(out,0,sizeof(*out));}
int64_t server_raft_host_ledger_count(unsigned gi,int kind){(void)gi;(void)kind;return -1;}
int server_raft_host_active(void){return 0;}
int server_raft_host_store_failed(void){return 0;}
int server_raft_host_inode_reaped(efs_ino_t ino,int *dead){(void)ino;*dead=0;return EFS_ERR_NOT_PRIMARY;}
void server_raft_host_inodes_reaped(const efs_ino_t *ino,uint32_t n,int *rc,uint8_t *dead)
{for(uint32_t i=0;i<n;i++){int d=0;rc[i]=server_raft_host_inode_reaped(ino[i],&d);dead[i]=d!=0;}}

#define KN 280
int main(void){
 const char *root=getenv("EFS_STORE_ROOT");
 if(!root||!*root){fprintf(stderr,"NOTRUN: EFS_STORE_ROOT unset\n");return 2;}
 int counts[]={1,4,14};
 static struct efsd_server s={.id=1,.node_count=1,.nwriters=2};
 pthread_mutex_init(&s.lock,NULL);s.nodes[0].id=1;
 struct efs_export ex={.id=1,.chunk_size=EFS_DEFAULT_CHUNK_SIZE};
 uint8_t *body,*out;
 assert(!posix_memalign((void**)&body,4096,EFS_FRAGMENT_SIZE));
 assert(!posix_memalign((void**)&out,4096,EFS_FRAGMENT_SIZE));
 memset(body,0x61,EFS_FRAGMENT_SIZE);
 uint8_t sum[EFS_SUM_SIZE],got[EFS_SUM_SIZE];efs_sum(body,EFS_FRAGMENT_SIZE,sum);
 char base[1024];snprintf(base,sizeof(base),"%s/k505-XXXXXX",root);assert(mkdtemp(base));
 for(int r=0;r<14;r++){snprintf(s.storage_paths[r],sizeof(s.storage_paths[r]),"%s/d%d",base,r);assert(!mkdir(s.storage_paths[r],0755));}
 strcpy(s.storage_path,s.storage_paths[0]);
 unsigned total=0;efs_ino_t ino=30000;
 for(int c=0;c<3;c++){
  uint32_t n=(uint32_t)counts[c];s.storage_path_count=n;ino++;
  uint32_t roots[KN];
  for(int i=0;i<KN;i++){
   uint32_t h=path_spread_hash(&s,ino,(uint32_t)i,0)%n;
   /* Spread displaced fragments evenly over the other roots. */
   roots[i]=n==1?0:(h+1+(uint32_t)i%(n-1))%n;
   efs_tls_chunk_gen=100;efs_tls_write_root=(int)roots[i];efs_tls_path_hint=EFS_PATH_HINT_SKIP;
   assert(!server_write_fragment_with_sum_sync(&s,&ex,ino,(uint32_t)i,0,body,EFS_FRAGMENT_SIZE,sum));
  }
  /* 0: displaced, cold cache; 1: displaced, cached; 2: home, cold cache. */
  for(int mode=0;mode<3;mode++){
   efs_ino_t cur=ino;
   if(mode==2){
    cur=++ino;
    for(int i=0;i<KN;i++){
     efs_tls_chunk_gen=100;efs_tls_path_hint=EFS_PATH_HINT_SKIP;
     efs_tls_write_root=(int)(path_spread_hash(&s,cur,(uint32_t)i,0)%n);
     assert(!server_write_fragment_with_sum_sync(&s,&ex,cur,(uint32_t)i,0,body,EFS_FRAGMENT_SIZE,sum));
    }
   }
   efs_tls_chunk_gen=100;
   if(mode!=1)memset(frag_loc_cache,0,sizeof(frag_loc_cache));
   k_hit=k_miss=0;k_hit_ns=k_miss_ns=0;
   uint64_t elapsed=0;
   for(int i=0;i<KN;i++){
    uint32_t len=EFS_FRAGMENT_SIZE;int ok=0;
    uint64_t a=k_now();k_active=1;
    int rc=server_read_fragment_with_sum(&s,&ex,cur,(uint32_t)i,0,out,&len,got,&ok);
    uint64_t b=k_now();k_active=0;elapsed+=b-a;
    if(rc||!ok||len!=EFS_FRAGMENT_SIZE||memcmp(out,body,len)){fprintf(stderr,"read failed rc=%d n=%u mode=%d i=%d\n",rc,n,mode,i);return 1;}
   }
   printf("K505 drives=%u case=%s reads=%d us_per_read=%.2f opens_hit=%.2f opens_miss=%.2f miss_open_us=%.2f miss_share=%.1f%%\n",
    n,mode==0?"displaced-cold":mode==1?"displaced-cached":"home-cold",KN,(double)elapsed/KN/1000,
    (double)k_hit/KN,(double)k_miss/KN,(double)k_miss_ns/KN/1000,100.0*(double)k_miss_ns/(double)elapsed);
   fflush(stdout);total+=KN;
  }
 }
 printf("RESULT K505 measured %u reads in %s\n",total,base);
 free(body);free(out);return total?0:2;
}
