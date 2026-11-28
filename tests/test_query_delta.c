/* Production disk builder: changes beyond the former in-memory ID limit must
 * retain incremental work and agree with an independent RAM catalog oracle. */
#include "efs/query_catalog.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <ftw.h>
#include <pthread.h>
#include "test_tmpdir.h"
static int failures;
#define CHECK(x) do {if(!(x)){fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x);failures++;}}while(0)
static int clean_fixture(const char *path,const struct stat *st,int kind,struct FTW *walk)
{(void)st;(void)kind;(void)walk;return remove(path);}
/* Prepare each phase's independent row updates before one KV batch. */
static int update_rows(struct efs_kv *kv,const efs_ino_t *ids,unsigned count,
                       uint64_t value,int directories)
{
    struct fixture_row {uint8_t key[EFS_KV_KEY_MAX],value[EFS_META_INO_BYTES];};
    struct fixture_row *rows=calloc(count,sizeof(*rows));
    struct efs_kv_item *items=calloc(count,sizeof(*items));
    if(!rows || !items){free(rows);free(items);return EFS_ERR_NOMEM;}
    int rc=EFS_OK;
    for(unsigned i=0;i<count && !rc;i++){
        struct efs_meta_row row;uint32_t kn=0;
        rc=efs_meta_apply_get_inode(kv,ids[i],&row);
        if(rc)break;
        if(directories)row.base_ctime=value;else row.base_size=value;
        rc=efs_kv_key_inode(efs_kv_inode_shard(ids[i]),ids[i],rows[i].key,&kn);
        if(!rc)rc=efs_meta_pack_inode(&row,rows[i].value,sizeof(rows[i].value));
        items[i]=(struct efs_kv_item){EFS_KV_PUT,rows[i].key,kn,rows[i].value,sizeof(rows[i].value)};
    }
    /* Retain several journal batches per delta, without one WAL append per
     * row. Alias discovery still has to sort across batch boundaries. */
    for(unsigned base=0;!rc && base<count;base+=256){
        unsigned n=count-base;if(n>256)n=256;
        rc=efs_kv_batch(kv,items+base,n);
    }
    free(items);free(rows);return rc;
}
static int run_fixture(int directory_fixture)
{
    char store[EFS_TEST_PATH],cache[EFS_TEST_PATH];efs_test_path(store,sizeof(store),"efs-query-delta-kv-XXXXXX");efs_test_path(cache,sizeof(cache),"efs-query-delta-cache-XXXXXX");
    CHECK(efs_test_mkdtemp(store));CHECK(efs_test_mkdtemp(cache));
    struct efs_kv_lsm_cfg cfg={EFS_KV_LSM_NOSYNC,0,4,0};
    struct efs_kv *kv=efs_kv_lsm_open(store,&cfg);CHECK(kv);if(!kv)return 1;
    struct efs_meta_attrs attrs={1000,1000,100};efs_ino_t dir;
    unsigned files=directory_fixture?64:4097;const char *n=getenv("EFS_QUERY_DELTA_FILES");
    if(n){unsigned long value=strtoul(n,NULL,10);if(value<4097 || value>100000)return 2;files=(unsigned)value;}
    unsigned lane_count=getenv("EFS_QUERY_DELTA_MULTI_LANES")?4:1;
    unsigned parents=0;efs_ino_t parent_ids[512];
    const char *p=getenv("EFS_QUERY_DELTA_PARENTS");
    if(p){unsigned long value=strtoul(p,NULL,10);if(value<1 || value>512)return 2;parents=(unsigned)value;}
    efs_ino_t *ids=calloc(files,sizeof(*ids));CHECK(ids);if(!ids){efs_kv_lsm_close(kv);return 1;}
    CHECK(!efs_meta_apply_init(kv,100));
    CHECK(!efs_meta_apply_mkdir(kv,&attrs,EFS_ROOT_INO,S_IFDIR|0755,"delta",&dir));
    uint64_t parent_salt=0;unsigned parent_candidate=0;
    if(parents)CHECK(!efs_meta_apply_export_salt(kv,&parent_salt));
    for(unsigned i=0;i<parents;i++){
        /* Adjacent parents still have different shards, while several
         * parent IDs share each shard: both alias cases remain exercised. */
        uint32_t shard=(efs_kv_inode_shard(dir)&1u)+2+2*(i&1u);
        char name[32];
        do {snprintf(name,sizeof(name),"parent-%u",parent_candidate++);}
        while(efs_kv_mkdir_shard(dir,name,parent_salt)!=shard);
        CHECK(!efs_meta_apply_mkdir(kv,&attrs,dir,S_IFDIR|0755,name,&parent_ids[i]));
        CHECK(efs_kv_inode_shard(parent_ids[i])==shard);
    }
    for(unsigned i=0;i<files;i++){
        char name[32];snprintf(name,sizeof(name),"file-%04u",i);
        CHECK(!efs_meta_apply_create_file(kv,&attrs,parents?parent_ids[i%parents]:dir,S_IFREG|0644,name,&ids[i]));
        if(getenv("EFS_QUERY_DELTA_LANES")){
            struct efs_meta_row row;uint8_t key[EFS_KV_KEY_MAX],value[EFS_META_INO_BYTES],lane[EFS_META_LANE_BYTES]={0};uint32_t kn;
            CHECK(!efs_meta_apply_get_inode(kv,ids[i],&row));row.active_lanes=(UINT64_C(1)<<lane_count)-1;
            CHECK(!efs_kv_key_inode(efs_kv_inode_shard(ids[i]),ids[i],key,&kn));
            CHECK(!efs_meta_pack_inode(&row,value,sizeof(value)));CHECK(!efs_kv_put(kv,key,kn,value,sizeof(value)));
            /* Canonical committed lane: EOF 8192, seq 1, one allocated chunk. */
            lane[6]=32;lane[31]=1;lane[63]=1;
            for(unsigned l=0;l<lane_count;l++){
                CHECK(!efs_kv_key_lane(efs_kv_lane_shard(ids[i],l),ids[i],row.generation,l,key,&kn));
                CHECK(!efs_kv_put(kv,key,kn,lane,sizeof(lane)));
            }
        }
    }
    /* Alias discovery must preserve all parents after sorting journal batches,
     * including links across parent shards and links outside the delta tree. */
    for(unsigned i=0;i<32;i++){
        char name[32],alias[32];snprintf(name,sizeof(name),"file-%04u",i);
        snprintf(alias,sizeof(alias),"alias-%04u",i);
        CHECK(!efs_meta_apply_link(kv,parents?parent_ids[i%parents]:dir,name,
            parents?parent_ids[(i+1)%parents]:EFS_ROOT_INO,alias,101));
    }
    /* The directory-closure oracle needs unrelated nonzero file stats, not
     * another scan of the large-ID fixture on every directory-only round. */
    if(directory_fixture)CHECK(!update_rows(kv,ids,32,4,0));
    struct efs_kv_lsm_snapshot *source=NULL;
    struct efs_query_catalog *old=NULL,*next=NULL,*oracle=NULL;
    CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
    CHECK(!efs_query_catalog_build_disk(cache,source,NULL,4<<20,NULL,NULL,&old));
    efs_kv_lsm_snapshot_release(source);source=NULL;
    const unsigned counts[]={1023,1024,1025,4096};
    for(unsigned round=0;old && !directory_fixture && round<4;round++){
        CHECK(!update_rows(kv,ids,counts[round],round+1,0));
        CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
        CHECK(!efs_query_catalog_build_disk(cache,source,old,4<<20,NULL,NULL,&next));
        CHECK(!efs_query_catalog_build(source,NULL,256<<20,NULL,NULL,&oracle));
        if(next && oracle){
            struct efs_query_build_times t=efs_query_catalog_build_times(next);
            printf("files=%u delta=%u refolded=%u rebuilt=%u stats_ms=%.3f\n",files,counts[round],efs_query_catalog_refolded(next),efs_query_catalog_rebuilt(next),t.stats_ns/1e6);
            if(!getenv("EFS_QUERY_DELTA_BASELINE"))CHECK(efs_query_catalog_refolded(next)==counts[round]);
            for(unsigned i=0;i<files;i++){
                struct efs_meta_row a,b;struct efs_meta_stat x,y;
                CHECK(!efs_query_catalog_inode(next,ids[i],&a,&x));
                CHECK(!efs_query_catalog_inode(oracle,ids[i],&b,&y));
                CHECK(!memcmp(&a,&b,sizeof(a)) && !memcmp(&x,&y,sizeof(x)));
            }
            struct efs_query_rollup a,b;
            CHECK(!efs_query_catalog_stats(next,dir,&a));CHECK(!efs_query_catalog_stats(oracle,dir,&b));CHECK(!memcmp(&a,&b,sizeof(a)));
            CHECK(!efs_query_catalog_stats(next,EFS_ROOT_INO,&a));CHECK(!efs_query_catalog_stats(oracle,EFS_ROOT_INO,&b));CHECK(!memcmp(&a,&b,sizeof(a)));
            for(unsigned i=0;i<parents;i++){
                CHECK(!efs_query_catalog_stats(next,parent_ids[i],&a));CHECK(!efs_query_catalog_stats(oracle,parent_ids[i],&b));CHECK(!memcmp(&a,&b,sizeof(a)));
            }
        }
        efs_query_catalog_free(oracle);oracle=NULL;efs_query_catalog_free(old);old=next;next=NULL;
        efs_kv_lsm_snapshot_release(source);source=NULL;
    }
    if(old && !directory_fixture && getenv("EFS_QUERY_DELTA_LANES")){
        for(unsigned phase=0;phase<2;phase++){
            efs_ino_t target=ids[files-1-phase];struct efs_meta_row row;
            uint8_t key[EFS_KV_KEY_MAX],lane[EFS_META_LANE_BYTES]={0};uint32_t kn;
            CHECK(!efs_meta_apply_get_inode(kv,target,&row));
            CHECK(!efs_kv_key_lane(efs_kv_lane_shard(target,lane_count-1),target,row.generation,lane_count-1,key,&kn));
            if(!phase){lane[6]=64;lane[14]=1;lane[15]=44;lane[31]=2;lane[63]=2;CHECK(!efs_kv_put(kv,key,kn,lane,sizeof(lane)));}
            else CHECK(!efs_kv_del(kv,key,kn));
            CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
            CHECK(!efs_query_catalog_build_disk(cache,source,old,4<<20,NULL,NULL,&next));
            CHECK(!efs_query_catalog_build(source,NULL,256<<20,NULL,NULL,&oracle));
            if(next && oracle){
                struct efs_meta_stat a,b;struct efs_query_rollup x,y;
                CHECK(!efs_query_catalog_inode(next,target,NULL,&a));CHECK(!efs_query_catalog_inode(oracle,target,NULL,&b));CHECK(!memcmp(&a,&b,sizeof(a)));
                CHECK(a.size==(phase?(lane_count>1?8192:0):16384) && a.alloc==lane_count-1+(phase?0:2));
                if(!getenv("EFS_QUERY_DELTA_BASELINE"))CHECK(efs_query_catalog_refolded(next)==1);
                CHECK(!efs_query_catalog_stats(next,dir,&x));CHECK(!efs_query_catalog_stats(oracle,dir,&y));CHECK(!memcmp(&x,&y,sizeof(x)));
                printf("lane-only=%s refolded=%u size=%llu alloc=%llu\n",phase?"absent":"changed",efs_query_catalog_refolded(next),(unsigned long long)a.size,(unsigned long long)a.alloc);
            }
            efs_query_catalog_free(oracle);oracle=NULL;efs_query_catalog_free(old);old=next;next=NULL;
            efs_kv_lsm_snapshot_release(source);source=NULL;
        }
    }
    /* Deleted old IDs and inserted candidate IDs must invalidate parents
     * without assuming that the two sorted inode streams align by ordinal. */
    for(unsigned phase=0;old && !directory_fixture && phase<2;phase++){
        for(unsigned i=0;i<2048;i++){
            char name[32];
            if(!phase){efs_ino_t added;snprintf(name,sizeof(name),"added-%04u",i);
                CHECK(!efs_meta_apply_create_file(kv,&attrs,dir,S_IFREG|0644,name,&added));}
            else {snprintf(name,sizeof(name),"file-%04u",i);CHECK(!efs_meta_apply_unlink(kv,parents?parent_ids[i%parents]:dir,name,200));}
        }
        CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
        CHECK(!efs_query_catalog_build_disk(cache,source,old,4<<20,NULL,NULL,&next));
        CHECK(!efs_query_catalog_build(source,NULL,256<<20,NULL,NULL,&oracle));
        if(next && oracle){
            struct efs_query_rollup a,b;
            CHECK(!efs_query_catalog_stats(next,dir,&a));CHECK(!efs_query_catalog_stats(oracle,dir,&b));CHECK(!memcmp(&a,&b,sizeof(a)));
            CHECK(a.tree_files==files+(parents?32:0)+(phase?0:2048));
            if(!getenv("EFS_QUERY_DELTA_BASELINE"))CHECK(efs_query_catalog_refolded(next)<files);
            struct efs_query_build_times timing=efs_query_catalog_build_times(next);
            printf("phase=%s refolded=%u tree_files=%llu stats_ms=%.3f\n",phase?"delete":"create",efs_query_catalog_refolded(next),(unsigned long long)a.tree_files,timing.stats_ns/1e6);
        }
        efs_query_catalog_free(oracle);oracle=NULL;efs_query_catalog_free(old);old=next;next=NULL;
        efs_kv_lsm_snapshot_release(source);source=NULL;
    }
    /* Removing a whole subtree must not refold every unrelated file simply
     * because an old edge's parent no longer exists in the candidate. */
    if(old){
        efs_ino_t removed;CHECK(!efs_meta_apply_mkdir(kv,&attrs,EFS_ROOT_INO,S_IFDIR|0755,"removed-subtree",&removed));
        efs_ino_t child;CHECK(!efs_meta_apply_create_file(kv,&attrs,removed,S_IFREG|0644,"leaf",&child));
        CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
        CHECK(!efs_query_catalog_build_disk(cache,source,old,4<<20,NULL,NULL,&next));
        efs_kv_lsm_snapshot_release(source);source=NULL;
        efs_query_catalog_free(old);old=next;next=NULL;
        CHECK(!efs_meta_apply_unlink(kv,removed,"leaf",400));
        CHECK(!efs_meta_apply_rmdir(kv,EFS_ROOT_INO,"removed-subtree",400));
        CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
        CHECK(!efs_query_catalog_build_disk(cache,source,old,4<<20,NULL,NULL,&next));
        CHECK(!efs_query_catalog_build(source,NULL,256<<20,NULL,NULL,&oracle));
        if(next && oracle){
            struct efs_query_rollup a,b;
            CHECK(!efs_query_catalog_stats(next,EFS_ROOT_INO,&a));CHECK(!efs_query_catalog_stats(oracle,EFS_ROOT_INO,&b));CHECK(!memcmp(&a,&b,sizeof(a)));
            CHECK(efs_query_catalog_refolded(next)<files);
            CHECK(efs_query_catalog_stats(next,removed,&a)==EFS_ERR_NOT_FOUND);
            printf("removed subtree: refolded=%u unrelated_files=%u\n",efs_query_catalog_refolded(next),files);
        }
        efs_query_catalog_free(oracle);oracle=NULL;efs_query_catalog_free(old);old=next;next=NULL;
        efs_kv_lsm_snapshot_release(source);source=NULL;
    }
    if(old && directory_fixture){
        /* Distinct changed directories need their common root as well.
         * Preserve the documented resource fallback and prove its result
         * still agrees with the full RAM oracle on both sides of the bound, and
         * a larger existing caller budget permits bounded scratch growth. */
        efs_ino_t dirs[1025];
        /* The closure bound counts directories, not occupied shards. Keep
         * both shard parities (and therefore both metadata groups), without
         * making thousands of unrelated catalog files in this fixture. */
        uint64_t salt=0;CHECK(!efs_meta_apply_export_salt(kv,&salt));
        unsigned candidate=0;
        for(unsigned i=0;i<1025;i++){
            char name[32];
            do {snprintf(name,sizeof(name),"dir-%u",candidate++);}
            while(efs_kv_mkdir_shard(EFS_ROOT_INO,name,salt)!=2+(i&1));
            CHECK(!efs_meta_apply_mkdir(kv,&attrs,EFS_ROOT_INO,S_IFDIR|0755,name,&dirs[i]));
            CHECK(efs_kv_inode_shard(dirs[i])==2+(i&1));
        }
        CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
        CHECK(!efs_query_catalog_build_disk(cache,source,old,4<<20,NULL,NULL,&next));
        efs_kv_lsm_snapshot_release(source);source=NULL;
        efs_query_catalog_free(old);old=next;next=NULL;
        for(unsigned round=0;old && round<3;round++){
            unsigned count=1023+round;
            CHECK(!update_rows(kv,dirs,count,300+round,1));
            CHECK(!efs_kv_lsm_snapshot_pin(kv,16<<20,&source));
            CHECK(!efs_query_catalog_build_disk(cache,source,old,(round==2?32:4)<<20,NULL,NULL,&next));
            CHECK(!efs_query_catalog_build(source,NULL,256<<20,NULL,NULL,&oracle));
            if(next && oracle){
                unsigned refolded=efs_query_catalog_refolded(next);
                CHECK(refolded==(round==1?files+parents+1027:count));
                for(unsigned i=0;i<1025;i++){
                    struct efs_meta_stat a,b;struct efs_query_rollup x,y;
                    CHECK(!efs_query_catalog_inode(next,dirs[i],NULL,&a));CHECK(!efs_query_catalog_inode(oracle,dirs[i],NULL,&b));CHECK(!memcmp(&a,&b,sizeof(a)));
                    CHECK(!efs_query_catalog_stats(next,dirs[i],&x));CHECK(!efs_query_catalog_stats(oracle,dirs[i],&y));CHECK(!memcmp(&x,&y,sizeof(x)));
                }
                for(unsigned i=0;i<files;i++){
                    struct efs_meta_row a,b;struct efs_meta_stat x,y;
                    CHECK(!efs_query_catalog_inode(next,ids[i],&a,&x));
                    CHECK(!efs_query_catalog_inode(oracle,ids[i],&b,&y));
                    CHECK(!memcmp(&a,&b,sizeof(a)) && !memcmp(&x,&y,sizeof(x)));
                }
                struct efs_query_rollup a,b;
                CHECK(!efs_query_catalog_stats(next,EFS_ROOT_INO,&a));CHECK(!efs_query_catalog_stats(oracle,EFS_ROOT_INO,&b));CHECK(!memcmp(&a,&b,sizeof(a)));
                printf("dirty-directory delta=%u closure=%u refolded=%u fallback=%s\n",count,count+1,refolded,round==1?"budget":"none");
            }
            efs_query_catalog_free(oracle);oracle=NULL;efs_query_catalog_free(old);old=next;next=NULL;
            efs_kv_lsm_snapshot_release(source);source=NULL;
        }
    }
    efs_query_catalog_free(old);efs_kv_lsm_close(kv);free(ids);
    /* Keep failing fixtures for diagnosis, but successful repeated oracles
     * must not consume the seed's tmpfs indefinitely. These are our mkdtemp
     * roots; physical traversal never follows a symlink outside them. */
    if(!failures){CHECK(!nftw(cache,clean_fixture,16,FTW_DEPTH|FTW_PHYS));CHECK(!nftw(store,clean_fixture,16,FTW_DEPTH|FTW_PHYS));}
    printf("query delta fixture=%s: %s\n",directory_fixture?"directories":"files",failures?"FAIL":"PASS");return failures?1:0;
}

/* Exercise the production worker stack, rather than the process main stack.
 * The incremental builder's admission-accounted scratch must fit independently
 * of that stack size, including when a restored generation is updated. */
static void *worker_fixture(void *unused)
{
    (void)unused;int rc=run_fixture(0);
    if(!rc && getenv("EFS_QUERY_DELTA_DIRS"))rc=run_fixture(1);
    return (void *)(uintptr_t)rc;
}
int main(void)
{
    pthread_attr_t attr;pthread_t thread;void *result;
    if(pthread_attr_init(&attr))return 1;
    int rc=pthread_attr_setstacksize(&attr,1u<<20);
    if(!rc)rc=pthread_create(&thread,&attr,worker_fixture,NULL);
    pthread_attr_destroy(&attr);
    if(rc || pthread_join(thread,&result))return 1;
    rc=(int)(uintptr_t)result;
    printf("query large delta: %s\n",rc?"FAIL":"PASS");
    return rc;
}
