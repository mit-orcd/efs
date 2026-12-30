#include <errno.h>
/* K340: a fresh fragment makes no per-root access() walk; a retry, a duplicate
 * or any store on roots this start did not format still walks and finds the
 * original copy, charging quota once. Real files, 4 and 14 roots. */
#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
/* -DK340_BASELINE builds this file against a tree without the field (red-before on devel). */
#ifdef K340_BASELINE
#define SET_FRESH(s, v) ((void)(s), (void)(v))
struct efs_put_first_ctx { uint8_t uuid[16]; uint32_t epoch, shard; uint64_t seq; };
static const struct efs_put_first_ctx *efs_tls_put_first_ctx;
static int server_put_stream_first(const uint8_t *u, uint32_t e, uint32_t sh, uint64_t q) { (void)u; (void)e; (void)sh; (void)q; return 0; }
static unsigned server_put_stream_first_count(void) { return 0; }
static void server_put_stream_first_release(const uint8_t *u, uint32_t f) { (void)u; (void)f; }
#else
#define SET_FRESH(s, v) ((s)->fresh_roots = (v))
#endif
#include <time.h>
#include <sys/stat.h>
static unsigned accesses;
static uint64_t access_ns;
static uint64_t now391(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
static int counting_access(const char *p,int m){uint64_t a=now391();int r=access(p,m),e=errno;uint64_t b=now391();__atomic_fetch_add(&accesses,1,__ATOMIC_RELAXED);__atomic_fetch_add(&access_ns,b-a,__ATOMIC_RELAXED);errno=e;return r;}
#define access counting_access
#define EFS_BENCH_BUILD
#include "../src/server/store.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "../src/server/store_nvme.c"
#include "../src/server/put_fence.c"
#include "test_tmpdir.h"
#undef access
/* No Raft host exists in this physical-store fixture. */
void server_raft_host_expiry_status(struct efs_expiry_status *out){memset(out,0,sizeof(*out));}
int64_t server_raft_host_ledger_count(unsigned gi,int kind){(void)gi;(void)kind;return -1;}
int server_raft_host_active(void){return 0;}
int server_raft_host_store_failed(void){return 0;}
int server_raft_host_inode_reaped(efs_ino_t ino,int *dead){(void)ino;*dead=0;return EFS_ERR_NOT_PRIMARY;}
void server_raft_host_inodes_reaped(const efs_ino_t *ino,uint32_t n,int *rc,uint8_t *dead)
{for(uint32_t i=0;i<n;i++){int d=0;rc[i]=server_raft_host_inode_reaped(ino[i],&d);dead[i]=d!=0;}}

/* One ticketed store as put_upload.c makes it: the stream context is set around nvme_put. */
static uint32_t run_shard;
static int put(struct efs_nvme_store *nv, const struct efs_frag_id *id, const uint8_t *body,
               const uint8_t *sum, uint64_t seq, int ticketed)
{
    struct efs_put_first_ctx st = {.uuid = {7, 7}, .epoch = 1, .shard = run_shard, .seq = seq};
    efs_tls_put_first_ctx = ticketed ? &st : NULL;
    int rc = nvme_put(nv, id, body, EFS_FRAGMENT_SIZE, sum);
    efs_tls_put_first_ctx = NULL;
    return rc;
}

static unsigned copies(struct efsd_server *s, struct efs_export *ex, efs_ino_t ino, uint32_t ci, int *root)
{
    unsigned n = 0;
    char p[8192];
    efs_tls_chunk_gen = 7; /* the generation nvme_put stored */
    for (uint32_t r = 0; r < s->storage_path_count; r++) {
        fragment_path_at(s, r, ex, ino, ci, 0, p, sizeof(p));
        if (!access(p, F_OK)) { n++; *root = (int)r; }
    }
    efs_tls_chunk_gen = 0;
    return n;
}


int main(int argc,char **argv)
{
 if(argc!=4){fprintf(stderr,"usage: %s fresh|restart roots base\n",argv[0]);return 2;}
 int restart=!strcmp(argv[1],"restart");
 unsigned n=(unsigned)atoi(argv[2]);
 if(!n||n>14)return 2;
 static struct efsd_server s={.id=1,.node_count=1,.nwriters=2,.quota=1ull<<34};
 pthread_mutex_init(&s.lock,NULL);s.nodes[0].id=1;s.storage_path_count=n;
 for(unsigned r=0;r<n;r++){snprintf(s.storage_paths[r],sizeof(s.storage_paths[r]),"%s/d%u",argv[3],r);if(!restart)assert(!mkdir(s.storage_paths[r],0755));}
 strcpy(s.storage_path,s.storage_paths[0]);
 struct efs_export ex={.id=1,.chunk_size=EFS_DEFAULT_CHUNK_SIZE};
 uint8_t *body;assert(!posix_memalign((void**)&body,4096,EFS_FRAGMENT_SIZE));memset(body,0x61,EFS_FRAGMENT_SIZE);
 uint8_t sum[EFS_SUM_SIZE];efs_sum(body,EFS_FRAGMENT_SIZE,sum);
 struct efs_nvme_store nv={.s=&s,.ex=&ex};
 s.fresh_roots=!restart;
 if(restart){uint64_t usage[EFS_MAX_STORAGE_PATHS];assert(server_compute_roots_usage(&s,usage)==EFS_OK);s.nodes[0].used=server_compute_local_usage(&s);}
 assert(!server_writer_pool_start(&s));
 run_shard=n+(restart?20:0);
 enum{N=140};uint64_t seq=1;
 /* Warm the worker path outside the measured interval. */
 struct efs_frag_id warm={.export_id=1,.ino=7000,.chunk_index=0,.fragment_index=0,.chunk_generation=7};
 assert(put(&nv,&warm,body,sum,seq++,0)==EFS_OK);
 for(int mode=0;mode<(restart?2:1);mode++){
   accesses=0;access_ns=0;
   uint64_t elapsed=0;
   efs_ino_t baseino=(mode==1||!restart)?100000:200000;
   for(int i=0;i<N;i++){
     /* Separate inodes avoid relying on a hint from the previous chunk. */
     struct efs_frag_id id={.export_id=1,.ino=baseino+100*i,.chunk_index=0,.fragment_index=0,.chunk_generation=7};
     uint64_t a=now391();
     int rc=put(&nv,&id,body,sum,seq++,mode==0);
     elapsed+=now391()-a;
     if(rc!=EFS_OK){fprintf(stderr,"upload failed rc=%d\n",rc);return 1;}
   }
   printf("K391 drives=%u case=%s uploads=%d us_per_upload=%.2f access_per_upload=%.2f access_us=%.2f access_share=%.1f%%\n",
      n,!restart?"fresh-new":mode==0?"restart-new":"restart-duplicate",N,(double)elapsed/N/1000,
      (double)accesses/N,(double)access_ns/N/1000,100.0*(double)access_ns/(double)elapsed);
   for(int i=0;i<N;i++){
      int root=-1;efs_ino_t ino=baseino+100*i;
      assert(copies(&s,&ex,ino,0,&root)==1);
   }
 }
 server_writer_pool_stop(&s);free(body);return 0;
}
