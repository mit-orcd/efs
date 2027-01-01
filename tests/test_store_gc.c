/* Real fragment files, two roots, stored-format changes and syscall failures. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <unistd.h>
#include <sys/stat.h>
#include <stdlib.h>
#include <string.h>
static int fault;
static __thread int read_calls, stat_calls;
static int gc_fstat(int f,struct stat *st){stat_calls++;return fstat(f,st);}
/* K267: ENOENT answers to fragment read opens, and a root that cannot be read. */
static int probe_misses;
static const char *bad_root;
static int aligned_allocs;
static int gc_memalign(void **p,size_t a,size_t n){__atomic_fetch_add(&aligned_allocs,1,__ATOMIC_RELAXED);return posix_memalign(p,a,n);}
static int gc_fsync(int fd){if(fault==5){errno=EIO;return -1;}return fsync(fd);}
static int gc_syncfs(int fd){if(fault==5){errno=EIO;return -1;}return syncfs(fd);}
static int gc_open(const char *p,int f,...){int m=0;if(f&O_CREAT){va_list a;va_start(a,f);m=va_arg(a,int);va_end(a);}int ro=(f&O_ACCMODE)==O_RDONLY&&(f&O_DIRECT);if(ro&&(fault==1||(bad_root&&!strncmp(p,bad_root,strlen(bad_root))&&p[strlen(bad_root)]=='/'))){errno=EACCES;return -1;}int fd=open(p,f,m);if(ro&&fd<0&&errno==ENOENT)__atomic_fetch_add(&probe_misses,1,__ATOMIC_RELAXED);return fd;}
static ssize_t gc_pread(int f,void*b,size_t n,off_t o){read_calls++;if(fault==2){errno=EIO;return -1;}if(fault==3)return 1;return pread(f,b,n,o);}
static int gc_unlink(const char*p){if(fault==4){errno=EACCES;return -1;}return unlink(p);}
#define EFS_BENCH_BUILD
#define posix_memalign gc_memalign
#define open gc_open
#define pread gc_pread
#define fstat gc_fstat
#define unlink gc_unlink
#define fsync gc_fsync
#define syncfs gc_syncfs
#include "../src/server/store.c"
#include "../src/server/cluster_nodes.c"
#include "../src/server/meta_nodes.c"
#include "../src/server/server_health.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"
#undef open
#undef pread
#undef fstat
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
/* The reclaim deleter's two durable steps: death bit, then whole-inode delete. */
/* The startup inventory efsd.c runs: the local counter is the full scan,
 * never the advisory usage.bin snapshot. */
static void startup_inventory(struct efsd_server *s)
{
    uint64_t used = server_compute_local_usage(s);
    assert(used != UINT64_MAX);
    pthread_mutex_lock(&s->lock);
    struct efs_node *local = server_local_node(s);
    assert(local);
    local->used = used;
    pthread_mutex_unlock(&s->lock);
}
static int gc_inode(struct efsd_server *s,efs_export_id_t eid,efs_ino_t ino){
 int rc=server_gc_death_set_many(s,eid,&ino,1);
 return rc!=EFS_OK?rc:server_gc_inode_delete(s,eid,ino,NULL,1);
}

/* I25 fixture helpers: whole-file copy (an object swap) and a byte flip. */
static void copy_file(const char *from,const char *to)
{
 int a=open(from,O_RDONLY);assert(a>=0);struct stat st;assert(!fstat(a,&st));
 uint8_t *b=malloc((size_t)st.st_size);assert(b&&pread(a,b,(size_t)st.st_size,0)==st.st_size);close(a);
 int z=open(to,O_WRONLY|O_TRUNC);assert(z>=0&&pwrite(z,b,(size_t)st.st_size,0)==st.st_size);close(z);free(b);
}
static void flip_byte(const char *path,off_t at)
{
 int z=open(path,O_RDWR);assert(z>=0);uint8_t c;assert(pread(z,&c,1,at)==1);c^=0x5a;
 assert(pwrite(z,&c,1,at)==1);close(z);
}
/* I25: GET and GC act only on a file whose record names exactly the
 * requested object; payload rot, another identity under the name and the
 * previous (payload-only digest) tail are refused with distinct codes. */
static void test_identity(struct efsd_server *s,struct efs_export *ex,uint8_t *body)
{
 uint8_t good[EFS_SUM_SIZE],sum[EFS_SUM_SIZE];efs_sum(body,EFS_FRAGMENT_SIZE,good);
 uint8_t *out;assert(!posix_memalign((void**)&out,4096,EFS_FRAGMENT_SIZE));
 {
  efs_ino_t ino=9000;
  ex->chunk_size=EFS_DEFAULT_CHUNK_SIZE;
  efs_tls_chunk_gen=300;efs_tls_write_root=0;efs_tls_path_hint=-1;
  for(uint32_t ci=0;ci<4;ci++)
   assert(!server_write_fragment_with_sum_sync(s,ex,ino,ci,0,body,EFS_FRAGMENT_SIZE,good));
  char p[4][8192];for(int i=0;i<4;i++)fragment_path_at(s,0,ex,ino,(uint32_t)i,0,p[i],sizeof(p[i]));
  uint32_t len=EFS_FRAGMENT_SIZE;int ok=0;
  assert(!server_read_fragment_with_sum(s,ex,ino,0,0,out,&len,sum,&ok));
  assert(ok==EFS_STORE_SUM_PRESENT&&len==EFS_FRAGMENT_SIZE&&!memcmp(sum,good,sizeof(sum))&&!memcmp(out,body,len));
  uint64_t refused=server_fragment_refusals();
  /* K592: the valid record is still verified, even with excess bytes. */
  {
   char logpath[EFS_TEST_PATH],log[16384];
   efs_test_path(logpath,sizeof(logpath),"efs-gc-length-XXXXXX");
   int sink=efs_test_mkstemp(logpath),saved=dup(STDERR_FILENO);
   fflush(stderr);assert(sink>=0&&saved>=0&&dup2(sink,STDERR_FILENO)>=0);
   const off_t end=EFS_FRAGMENT_SIZE+4096;
   const off_t extra[]={1,4096};
   for(int i=0;i<2;i++){
    assert(!truncate(p[0],end+extra[i]));
    len=EFS_FRAGMENT_SIZE;ok=0;
    memset(out,0,len);memset(sum,0,sizeof(sum));
    assert(!server_read_fragment_with_sum(s,ex,ino,0,0,out,&len,sum,&ok));
    assert(ok==EFS_STORE_SUM_PRESENT&&len==EFS_FRAGMENT_SIZE);
    assert(!memcmp(sum,good,sizeof(sum))&&!memcmp(out,body,len));
    assert(server_fragment_refusals()==refused);
   }
   fflush(stderr);assert(dup2(saved,STDERR_FILENO)>=0);close(saved);
   ssize_t got=pread(sink,log,sizeof(log)-1,0);assert(got>0);log[got]=0;close(sink);
   const char *hit=strstr(log,"fragment longer than written");
   assert(hit&&strstr(hit,p[0])&&!strstr(hit+1,"fragment longer than written"));
   assert(!truncate(p[0],end));
   len=EFS_FRAGMENT_SIZE;
   read_calls=stat_calls=0;
   assert(!server_read_fragment_with_sum(s,ex,ino,0,0,out,&len,sum,&ok));
   assert(read_calls==1&&!stat_calls);
   assert(ok==EFS_STORE_SUM_PRESENT&&len==EFS_FRAGMENT_SIZE&&!memcmp(out,body,len));
  }
  /* Object swap: chunk 1's complete, self-consistent file under chunk 0's
   * name. Same payload bytes and digest: only identity can tell. */
  copy_file(p[1],p[0]);len=EFS_FRAGMENT_SIZE;
  assert(server_read_fragment_with_sum(s,ex,ino,0,0,out,&len,sum,&ok)==EFS_ERR_FRAG_IDENTITY&&!ok);
  assert(server_delete_fragment_if_sum(s,ex,ino,0,0,good)==EFS_ERR_FRAG_IDENTITY&&!access(p[0],F_OK));
  /* Another generation of the same name. */
  efs_tls_chunk_gen=400;len=EFS_FRAGMENT_SIZE;
  char g[8192];fragment_path_at(s,0,ex,ino,1,0,g,sizeof(g));
  assert(!rename(p[1],g)); /* gen-300 bytes now named generation 400 */
  assert(server_read_fragment_with_sum(s,ex,ino,1,0,out,&len,sum,&ok)==EFS_ERR_FRAG_IDENTITY);
  assert(!rename(g,p[1]));efs_tls_chunk_gen=300;
  /* Payload rot. */
  flip_byte(p[2],100);len=EFS_FRAGMENT_SIZE;
  assert(server_read_fragment_with_sum(s,ex,ino,2,0,out,&len,sum,&ok)==EFS_ERR_CHECKSUM);
  /* Identity bytes rotted on disk: bound digest. */
  flip_byte(p[3],EFS_FRAGMENT_SIZE+24);len=EFS_FRAGMENT_SIZE;
  assert(server_read_fragment_with_sum(s,ex,ino,3,0,out,&len,sum,&ok)==EFS_ERR_CHECKSUM);
  assert(server_delete_fragment_if_sum(s,ex,ino,3,0,good)==EFS_ERR_CHECKSUM&&!access(p[3],F_OK));
  /* The previous on-disk format: payload then a 4 KiB tail page starting
   * with a bare digest. */
  {
   int z=open(p[2],O_WRONLY|O_TRUNC);assert(z>=0);
   assert(pwrite(z,body,EFS_FRAGMENT_SIZE,0)==EFS_FRAGMENT_SIZE);
   uint8_t tail[4096]={0};memcpy(tail,good,EFS_SUM_SIZE);
   assert(pwrite(z,tail,sizeof(tail),EFS_FRAGMENT_SIZE)==(ssize_t)sizeof(tail));close(z);
   len=EFS_FRAGMENT_SIZE;int rc=server_read_fragment_with_sum(s,ex,ino,2,0,out,&len,sum,&ok);
   assert(rc==EFS_ERR_FRAG_FORMAT&&!ok);
   assert(server_delete_fragment_if_sum(s,ex,ino,2,0,good)==EFS_ERR_FRAG_FORMAT);
   assert(!access(p[2],F_OK));
  }
  /* D42: the removed buffered layout (payload || bare 128-byte record) is
   * not this build's format, even with a valid record: GET and GC refuse it. */
  {
   uint8_t rec[4096];int z=open(p[1],O_RDONLY);assert(z>=0);
   assert(pread(z,rec,sizeof(rec),EFS_FRAGMENT_SIZE)==(ssize_t)sizeof(rec));close(z);
   z=open(p[1],O_WRONLY|O_TRUNC);assert(z>=0);
   assert(pwrite(z,body,EFS_FRAGMENT_SIZE,0)==EFS_FRAGMENT_SIZE);
   assert(pwrite(z,rec,EFS_FRAG_RECORD_BYTES,EFS_FRAGMENT_SIZE)==EFS_FRAG_RECORD_BYTES);close(z);
   len=EFS_FRAGMENT_SIZE;
   assert(server_read_fragment_with_sum(s,ex,ino,1,0,out,&len,sum,&ok)!=EFS_OK&&!ok);
   assert(server_delete_fragment_if_sum(s,ex,ino,1,0,good)!=EFS_OK&&!access(p[1],F_OK));
  }
  assert(!unlink(p[1])); /* the refused file is left for an operator */
  /* D42 audit: an unclean stop leaves a torn file (record cut short, or
   * the payload itself). Refused on GET, never served short or padded. */
  for(uint32_t ci=4;ci<6;ci++){
   assert(!server_write_fragment_with_sum_sync(s,ex,ino,ci,0,body,EFS_FRAGMENT_SIZE,good));
   char t[8192];fragment_path_at(s,0,ex,ino,ci,0,t,sizeof(t));
   assert(!truncate(t,ci==4?EFS_FRAGMENT_SIZE+EFS_FRAG_RECORD_BYTES/2:EFS_FRAGMENT_SIZE/2));
   len=EFS_FRAGMENT_SIZE;
   assert(server_read_fragment_with_sum(s,ex,ino,ci,0,out,&len,sum,&ok)==EFS_ERR_CHECKSUM&&!ok);
   assert(!unlink(t));
  }
  assert(server_fragment_refusals()>=refused+8);
  assert(gc_inode(s,1,ino)==EFS_OK);
  startup_inventory(s);assert(!s->nodes[0].used);
 }
 free(out);
}
/* K267: a GET with no cached location opens the writer's home root first.
 * A fragment written elsewhere is still found in the old order, and a root
 * that cannot be read still gives the old answer. */
#define NROOTS 14
static int probe_get(struct efsd_server *s,struct efs_export *ex,efs_ino_t ino,uint32_t ci,
                     const uint8_t *body,uint8_t *out)
{
 uint8_t sum[EFS_SUM_SIZE];uint32_t len=EFS_FRAGMENT_SIZE;int ok=0;
 memset(frag_loc_cache,0,sizeof(frag_loc_cache));memset(out,0,len);probe_misses=0;aligned_allocs=0;
 int rc=server_read_fragment_with_sum(s,ex,ino,ci,0,out,&len,sum,&ok);
 if(rc==EFS_OK)assert(ok==EFS_STORE_SUM_PRESENT&&len==EFS_FRAGMENT_SIZE&&!memcmp(out,body,len));
 return rc;
}
/* Keep checking the original search order when no location is known at all,
 * as after an allocation failure or for a file copied in externally. */
static void forget_root_locations(void)
{
 memset(frag_loc_cache,0,sizeof(frag_loc_cache));
 if(frag_idx)memset(frag_idx,0,frag_idx_cap*sizeof(*frag_idx));
 frag_idx_count=0;
}
static void test_root_probe(const uint8_t *body)
{
 static struct efsd_server s={.id=3,.node_count=1,.storage_path_count=NROOTS,.nwriters=2};
 static char dir[NROOTS][EFS_TEST_PATH];
 pthread_mutex_init(&s.lock,NULL);s.nodes[0].id=3;
 for(int i=0;i<NROOTS;i++){efs_test_path(dir[i],sizeof(dir[i]),"efs-probe-XXXXXX");assert(efs_test_mkdtemp(dir[i]));strcpy(s.storage_paths[i],dir[i]);}
 strcpy(s.storage_path,dir[0]);
 struct efs_export ex={.id=1,.chunk_size=EFS_DEFAULT_CHUNK_SIZE};
 uint8_t sum[EFS_SUM_SIZE],*out;efs_sum(body,EFS_FRAGMENT_SIZE,sum);
 assert(!posix_memalign((void**)&out,4096,EFS_FRAGMENT_SIZE));
 efs_tls_chunk_gen=900;efs_tls_write_root=-1;efs_tls_path_hint=-1;
 assert(!server_writer_pool_start(&s));
 /* The real writer pool places these: empty roots, so each goes home. */
 int home[64],h=-1;uint32_t hc=0;unsigned used=0;
 for(uint32_t ci=0;ci<64;ci++){
  assert(!server_write_fragment_with_sum(&s,&ex,600,ci,0,body,EFS_FRAGMENT_SIZE,sum));
  home[ci]=server_find_fragment_root(&s,&ex,600,ci,0);assert(home[ci]>=0);used|=1u<<home[ci];
  assert(!probe_get(&s,&ex,600,ci,body,out)&&!probe_misses);
  assert(aligned_allocs==1); /* one aligned buffer per GET, read into directly */
  if(home[ci]>0&&home[ci]<NROOTS-2&&h<0){h=home[ci];hc=ci;}
 }
 assert(__builtin_popcount(used)>=8&&h>0);
 server_writer_pool_stop(&s);
 /* The root count changed since the write: a wrong home, still found. */
 s.storage_path_count=NROOTS-1;
 for(uint32_t ci=0;ci<64;ci++)
  assert(probe_get(&s,&ex,600,ci,body,out)==(home[ci]<NROOTS-1?EFS_OK:EFS_ERR_NOT_FOUND));
 s.storage_path_count=NROOTS;
 /* Written outside its home (home full or failed): the retained location,
  * or, without one, home followed by 0..n-1. */
 for(int r=0;r<NROOTS;r++){
  if(r==h)continue;
  assert(!server_unlink_fragment_files(&s,&ex,600,hc,0));
  efs_tls_write_root=r;
  assert(!server_write_fragment_with_sum_sync(&s,&ex,600,hc,0,body,EFS_FRAGMENT_SIZE,sum));
  assert(!probe_get(&s,&ex,600,hc,body,out)&&!probe_misses);
  forget_root_locations();
  assert(!probe_get(&s,&ex,600,hc,body,out)&&probe_misses==1+r-(h<r));
  if(r==h-1||r==h+1){
   /* Home unreadable: the good copy is served from either side. */
   forget_root_locations();
   bad_root=dir[h];assert(!probe_get(&s,&ex,600,hc,body,out));bad_root=NULL;
   /* Home missing altogether: found. */
   char away[EFS_TEST_PATH+8];snprintf(away,sizeof(away),"%s.away",dir[h]);
   assert(!rename(dir[h],away));assert(!probe_get(&s,&ex,600,hc,body,out));assert(!rename(away,dir[h]));
  }
 }
 /* K462: fragments the rule before the mix placed are found; the extra looks
  * are the roots the scan passes, until the location cache holds the root. */
 unsigned extra=0;
 assert(!server_writer_pool_start(&s));
 for(uint32_t ci=0;ci<64;ci++){
  uint64_t k=4096*5ULL^ci*0x9E3779B97F4A7C15ULL^(uint64_t)s.id*0x94D049BB133111EBULL;
  int old=(int)((uint32_t)(k^(k>>32))%NROOTS),new=(int)(path_spread_hash(&s,4096*5,ci,0)%NROOTS);
  efs_tls_write_root=old;
  assert(!server_write_fragment_with_sum_sync(&s,&ex,4096*5,ci,0,body,EFS_FRAGMENT_SIZE,sum));
  assert(!probe_get(&s,&ex,4096*5,ci,body,out)&&!probe_misses);
  forget_root_locations();
  assert(!probe_get(&s,&ex,4096*5,ci,body,out));
  assert(probe_misses==(old==new?0:1+old-(new<old)));
  extra+=probe_misses;probe_misses=0;
  uint32_t len=EFS_FRAGMENT_SIZE;int ok=0;
  assert(!server_read_fragment_with_sum(&s,&ex,4096*5,ci,0,out,&len,sum,&ok)&&!probe_misses);
  efs_sum(body,EFS_FRAGMENT_SIZE,sum);
 }
 server_writer_pool_stop(&s);
 printf("K462 old placement, %d roots: %u extra looks in 64 first reads, 0 in the second\n",NROOTS,extra);
 assert(!server_unlink_fragment_files(&s,&ex,600,hc,0));
 assert(probe_get(&s,&ex,600,hc,body,out)==EFS_ERR_NOT_FOUND);
 bad_root=dir[h];assert(probe_get(&s,&ex,600,hc,body,out)==EFS_ERR_IO);bad_root=NULL;
 /* In its home, a broken lower root is no longer on the way. */
 efs_tls_write_root=h;
 assert(!server_write_fragment_with_sum_sync(&s,&ex,600,hc,0,body,EFS_FRAGMENT_SIZE,sum));
 bad_root=dir[h-1];assert(!probe_get(&s,&ex,600,hc,body,out)&&!probe_misses);bad_root=NULL;
 /* A torn copy never hides a good one, wherever the two sit; with no good
  * copy the answer is the lowest root's, as the 0..n-1 scan gave it. */
 const int pair[][2]={{h,h-1},{h,h+1},{h-1,h+1},{h+1,h-1}}; /* torn, good */
 for(int i=0;i<4;i++){
  char torn[8192];
  assert(!server_unlink_fragment_files(&s,&ex,600,hc,0));
  efs_tls_write_root=pair[i][1];
  assert(!server_write_fragment_with_sum_sync(&s,&ex,600,hc,0,body,EFS_FRAGMENT_SIZE,sum));
  efs_tls_write_root=pair[i][0]; /* last: the location cache now names it */
  assert(!server_write_fragment_with_sum_sync(&s,&ex,600,hc,0,body,EFS_FRAGMENT_SIZE,sum));
  fragment_path_at(&s,(uint32_t)pair[i][0],&ex,600,hc,0,torn,sizeof(torn));
  /* K592: read and report the intact overlong home copy first. */
  if(i==0){
   uint64_t before=server_fragment_refusals(),long_before=fragment_long_reads;
   assert(!truncate(torn,EFS_FRAGMENT_SIZE+4096+1));
   forget_root_locations();
   assert(!probe_get(&s,&ex,600,hc,body,out));
   assert(server_fragment_refusals()==before && fragment_long_reads==long_before+1);
   frag_loc_note(ex.id,600,hc,0,efs_tls_chunk_gen,(uint32_t)pair[i][0]);
  }
  assert(!truncate(torn,EFS_FRAGMENT_SIZE/2));
  uint8_t got[EFS_SUM_SIZE];uint32_t len=EFS_FRAGMENT_SIZE;int ok=0;
  assert(!server_read_fragment_with_sum(&s,&ex,600,hc,0,out,&len,got,&ok)); /* cache hit */
  assert(ok==EFS_STORE_SUM_PRESENT&&len==EFS_FRAGMENT_SIZE&&!memcmp(out,body,len));
  uint64_t refused=server_fragment_refusals();
   forget_root_locations();
  assert(!probe_get(&s,&ex,600,hc,body,out));
  /* Logged when the scan meets it: at home, or before the good copy. */
  assert(server_fragment_refusals()==refused+(pair[i][0]==h||pair[i][0]<pair[i][1]));
  char good[8192];fragment_path_at(&s,(uint32_t)pair[i][1],&ex,600,hc,0,good,sizeof(good));
  assert(!unlink(good));
  assert(probe_get(&s,&ex,600,hc,body,out)==EFS_ERR_CHECKSUM);
  /* Integrity beats I/O error beats not-found: the GET handler answers an I/O
   * error as "not found", so a refusal met anywhere must not be lost to it. */
  const int torn_root=pair[i][0];
  bad_root=dir[torn_root?0:NROOTS-1];assert(probe_get(&s,&ex,600,hc,body,out)==EFS_ERR_CHECKSUM);bad_root=NULL; /* unreadable below, or above if the torn copy is at 0 */
  bad_root=dir[NROOTS-1];assert(probe_get(&s,&ex,600,hc,body,out)==EFS_ERR_CHECKSUM);bad_root=NULL; /* unreadable above */
  bad_root=dir[torn_root];assert(probe_get(&s,&ex,600,hc,body,out)==EFS_ERR_IO);bad_root=NULL; /* the torn one itself cannot be read */
 }
 assert(gc_inode(&s,1,600)==EFS_OK);
 efs_tls_write_root=0;free(out);
}
int main(int argc,char **argv){
 assert(argc==1 || (argc==2 && !strcmp(argv[1],"unlimited")));
 char a[EFS_TEST_PATH],b[EFS_TEST_PATH];efs_test_path(a,sizeof(a),"efs-gc-a-XXXXXX");efs_test_path(b,sizeof(b),"efs-gc-b-XXXXXX");assert(efs_test_mkdtemp(a)&&efs_test_mkdtemp(b));
 struct efsd_server s={.id=1,.node_count=1,.storage_path_count=2,.quota=argc==2?0:1ull<<30};
 pthread_mutex_init(&s.lock,NULL);s.nodes[0].id=1;strcpy(s.storage_paths[0],a);strcpy(s.storage_paths[1],b);strcpy(s.storage_path,a);
 struct efs_export ex={.id=1,.chunk_size=EFS_DEFAULT_CHUNK_SIZE};
 uint8_t *body;assert(!posix_memalign((void**)&body,4096,EFS_FRAGMENT_SIZE));memset(body,0x61,EFS_FRAGMENT_SIZE);
 uint8_t sum[EFS_SUM_SIZE],wrong[EFS_SUM_SIZE];memset(sum,0x62,sizeof(sum));memset(wrong,0x63,sizeof(wrong));
 for(int pass=0;pass<=1;pass++){
  ex.chunk_size=EFS_DEFAULT_CHUNK_SIZE;
  efs_tls_chunk_gen=100+pass;
  char paths[2][8192];
  for(int root=0;root<2;root++){efs_tls_write_root=root;assert(!server_write_fragment_with_sum_sync(&s,&ex,42,0,0,body,EFS_FRAGMENT_SIZE,sum));fragment_path_at(&s,root,&ex,42,0,0,paths[root],sizeof(paths[root]));}
  assert(s.nodes[0].used==2*EFS_FRAGMENT_SIZE);
  assert(server_compute_local_usage(&s)==2*EFS_FRAGMENT_SIZE);
  server_usage_save(&s); /* deliberately stale after the subsequent deletes */
  ex.chunk_size=EFS_MAX_CHUNK_SIZE; /* restart with no learned geometry */
  assert(server_delete_fragment_if_sum(&s,&ex,42,0,0,wrong)==EFS_ERR_EXIST);
  for(int f=1;f<=4;f++){fault=f;assert(server_delete_fragment_if_sum(&s,&ex,42,0,0,sum)==EFS_ERR_IO);fault=0;assert(!access(paths[0],F_OK)&&!access(paths[1],F_OK));assert(s.nodes[0].used==2*EFS_FRAGMENT_SIZE);}
  uint64_t removed=s.gc_removed_fragments;
  fault=5;assert(server_delete_fragment_if_sum(&s,&ex,42,0,0,sum)==EFS_ERR_IO);fault=0;
  assert(s.gc_removed_fragments==removed+1); /* unlink happened, ACK must wait for sync */
  fault=5;assert(server_delete_fragment_if_sum(&s,&ex,42,0,0,sum)==EFS_ERR_IO);fault=0;
  assert(s.gc_removed_fragments==removed+1); /* absent-file retry still syncs */
  assert(!server_delete_fragment_if_sum(&s,&ex,42,0,0,sum));assert(s.gc_removed_fragments==removed+2&&!s.nodes[0].used);
  assert(access(paths[0],F_OK)&&access(paths[1],F_OK));assert(!server_compute_local_usage(&s));
  assert(!server_delete_fragment_if_sum(&s,&ex,42,0,0,sum)&&s.gc_removed_fragments==removed+2);
  s.nodes[0].used=123456;startup_inventory(&s);
  assert(s.nodes[0].used==0); /* crash snapshot cannot resurrect quota charges */
  struct efs_msg_gc_status_reply status;server_gc_status(&s,&status);
  assert(status.version==6&&status.removed_fragments==removed+2&&status.delete_errors>0);
  assert(status.last_delete_age_ms<10000);
  assert(status.io[0].ops && status.io[0].bytes && status.io[0].errors);
  assert(status.io[1].ops && !status.io[1].bytes && status.io[1].errors);
  assert(status.io[2].ops && !status.io[2].bytes && status.io[2].errors);
  s.gc_pass_start_us=gc_clock_us();s.gc_last_pass_us=s.gc_pass_start_us;
  s.gc_first_seen_us[0]=s.gc_pass_start_us;server_gc_status(&s,&status);
  assert(status.pass_elapsed_ms<10000 && status.last_pass_age_ms<10000);
  assert(status.first_seen_age_ms[0]<10000);
  s.gc_last_pass_us=gc_clock_us()+1000;server_gc_status(&s,&status);
  assert(status.last_pass_age_ms==0); /* concurrent newer clock sample */
 }
 assert(s.gc_removed_fragments==4&&s.gc_removed_payload_bytes==4*EFS_FRAGMENT_SIZE);
 assert(server_delete_fragment_if_sum(NULL,&ex,42,0,0,sum)==EFS_ERR_INVAL);
 /* Lost ACK: retry may be scheduled on another root, but probe must
  * find the original body and charge exactly once. */
 ex.chunk_size=EFS_DEFAULT_CHUNK_SIZE;
 efs_tls_chunk_gen=777;efs_tls_write_root=0;efs_tls_path_hint=EFS_PATH_HINT_SKIP;
 assert(!server_write_fragment_with_sum_sync(&s,&ex,777,0,0,body,EFS_FRAGMENT_SIZE,sum));
 assert(s.nodes[0].used==EFS_FRAGMENT_SIZE);
 efs_tls_write_root=1;efs_tls_path_hint=-1;
 int retry_root=server_find_fragment_root(&s,&ex,777,0,0);assert(retry_root==0);
 efs_tls_write_root=retry_root;
 assert(!server_write_fragment_with_sum_sync(&s,&ex,777,0,0,body,EFS_FRAGMENT_SIZE,sum));
 assert(s.nodes[0].used==EFS_FRAGMENT_SIZE&&server_compute_local_usage(&s)==EFS_FRAGMENT_SIZE);
 char duplicate[8192];fragment_path_at(&s,1,&ex,777,0,0,duplicate,sizeof(duplicate));assert(access(duplicate,F_OK));
 assert(gc_inode(&s,1,777)==EFS_OK&&s.nodes[0].used==0);
 efs_tls_path_hint=-1;
 ex.chunk_size=EFS_DEFAULT_CHUNK_SIZE;efs_tls_chunk_gen=200;
 for(int root=0;root<2;root++)for(unsigned ci=0;ci<70;ci++){
  efs_tls_write_root=root;
  assert(!server_write_fragment_with_sum_sync(&s,&ex,84,ci,0,body,EFS_FRAGMENT_SIZE,sum));
 }
 { efs_ino_t dead=84; assert(server_gc_death_set_many(&s,1,&dead,1)==EFS_OK); }
 assert(server_write_fragment_with_sum_sync(&s,&ex,84,71,0,body,EFS_FRAGMENT_SIZE,sum)==EFS_ERR_STALE);
 assert(server_gc_inode_delete(&s,1,84,NULL,1)==EFS_OK && s.nodes[0].used==0); /* 140 files, beyond one 128-entry slice */
 assert(gc_inode(&s,1,84)==EFS_OK);
 assert(gc_inode(&s,1,84)==EFS_OK);
 efs_tls_write_root=0;
 assert(!server_write_fragment_with_sum_sync(&s,&ex,4180,0,0,body,EFS_FRAGMENT_SIZE,sum));
 assert(gc_inode(&s,1,4180)==EFS_OK); /* adjacent bitmap bit preserves old fence */
 startup_inventory(&s);assert(s.nodes[0].used==0);
 assert(server_write_fragment_with_sum_sync(&s,&ex,84,71,0,body,EFS_FRAGMENT_SIZE,sum)==EFS_ERR_STALE);
 /* A failed death-fence sync preserves physical bytes for a durable retry. */
 efs_tls_write_root=0;
 assert(!server_write_fragment_with_sum_sync(&s,&ex,126,0,0,body,EFS_FRAGMENT_SIZE,sum));
 fault=5;assert(gc_inode(&s,1,126)==EFS_ERR_IO);fault=0;
 assert(s.nodes[0].used==EFS_FRAGMENT_SIZE);
 assert(gc_inode(&s,1,126)==EFS_OK && !s.nodes[0].used);
 assert(gc_inode(&s,1,42)==EFS_OK);
 /* Empty sharded path scaffolding must not accumulate after file deletion. */
 for(unsigned root=0;root<2;root++) {
  char path[8192];snprintf(path,sizeof(path),"%s/data/exports/1",s.storage_paths[root]);
  DIR *d=opendir(path);assert(d);struct dirent *entry;
  while((entry=readdir(d))) assert(!strcmp(entry->d_name,".") || !strcmp(entry->d_name,".."));
  assert(!closedir(d));
 }
 test_identity(&s,&ex,body);
 test_root_probe(body);
 /* Corrupt fence pages fail PUT closed, including an adjacent live inode. */
 char fence[8192];inode_death_path(&s,1,84,fence);
 int f=open(fence,O_WRONLY);assert(f>=0);uint8_t corrupt=255;
 assert(pwrite(f,&corrupt,1,0)==1 && !close(f));
 __atomic_fetch_add(&inode_gc_epoch,1,__ATOMIC_RELEASE);
 assert(server_write_fragment_with_sum_sync(&s,&ex,8276,0,0,body,EFS_FRAGMENT_SIZE,sum)==EFS_ERR_IO);
 assert(!s.nodes[0].used);
 free(body);printf("store GC: two roots, O_DIRECT only (buffered layout refused), quota recount, checksum protection, I25 identity/format refusal, syscall failures and idempotent deletion PASS\n");return 0;
}
