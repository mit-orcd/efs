#include "efs/publication.h"
#include "efs/session.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
static struct efs_msg_publication request(uint64_t seq)
{
    struct efs_msg_publication r={0};
    r.id.client_uuid[0]=1;r.id.session_epoch=1;r.id.seq=seq;
    r.rec.ino=123;r.rec.file_generation=456;r.rec.chunk_generation=seq;
    r.rec.publish_flags=EFS_CHUNK_REC_F_CAPTURED_FILEID|EFS_CHUNK_REC_F_CAPTURED_EPOCH;
    r.size=64;
    for(unsigned i=0;i<EFS_NUM_FRAGMENTS;i++) r.rec.nodes[i]=i+1;
    return r;
}
static struct efs_meta_pub intent(const struct efs_msg_publication *r)
{
    struct efs_meta_pub p;
    assert(efs_publication_from_request(r,&p)==EFS_OK);
    p.publication_id=r->id;p.durable_result=1;return p;
}
static void durable_order(void)
{
    struct efs_kv *kv=efs_kv_mem_create();assert(kv);
    assert(efs_meta_apply_init(kv,1)==EFS_OK);
    struct efs_meta_attrs attrs={0,0,1};efs_ino_t ino;struct efs_meta_row row;
    assert(efs_meta_apply_create_file(kv,&attrs,EFS_ROOT_INO,S_IFREG|0644,"ack",&ino)==EFS_OK);
    assert(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK);
    struct efs_msg_publication a=request(10),b=request(11);
    a.rec.ino=b.rec.ino=ino;a.rec.file_generation=b.rec.file_generation=row.generation;
    assert(efs_session_create(kv,a.id.client_uuid,1)==EFS_OK);
    uint32_t shard=efs_kv_lane_shard(ino,0);
    assert(efs_session_register(kv,a.id.client_uuid,1,shard)==EFS_OK);
    assert(efs_session_establish(kv,shard,a.id.client_uuid,1)==EFS_OK);
    struct efs_meta_pub pb=intent(&b);assert(efs_meta_apply_publish(kv,&pb)==EFS_OK);
    struct efs_meta_pub pa=intent(&a);assert(efs_meta_apply_publish(kv,&pa)==EFS_ERR_STALE);
    assert(efs_meta_apply_publication_retire(kv,&pa)==EFS_OK);
    /* Lost retirement reply: the retire is idempotent. */
    assert(efs_meta_apply_publication_retire(kv,&pa)==EFS_OK);
    assert(efs_meta_apply_publication_retire(kv,&pb)==EFS_OK);
    assert(efs_meta_apply_publish(kv,&pa)==EFS_ERR_STALE);
    assert(efs_meta_apply_publish(kv,&pb)==EFS_ERR_STALE);
    efs_kv_mem_free(kv);
}
static int parse(const struct efs_msg_publication *r)
{
    struct efs_meta_pub p;
    return efs_publication_from_request(r,&p);
}
static void ticket_identity(void)
{
    struct efs_msg_publication r=request(99);r.rec.publish_flags|=EFS_CHUNK_REC_F_FRESH_OBJECT;
    r.ticketed=1;r.put_id=r.id;r.put_id.seq=55;r.put_fragment_len=64;r.put_member_mask=15;
    r.rec.chunk_generation=efs_meta_candidate_gen(r.put_id.client_uuid,r.put_id.session_epoch,55,r.rec.chunk_index,0);
    assert(parse(&r)==EFS_OK);
    struct efs_msg_publication changed=r;changed.put_id.session_epoch++;
    assert(parse(&changed)==EFS_ERR_INVAL);
    changed=r;changed.ticketed=0;
    assert(parse(&changed)==EFS_ERR_INVAL);
}

int main(void)
{
    struct efs_msg_publication r=request(99);struct efs_meta_pub p=intent(&r);
    uint8_t before[EFS_HASH_SIZE],after[EFS_HASH_SIZE];
    assert(!efs_publication_digest(&p,before));
    r.rec.publish_flags|=EFS_CHUNK_REC_F_FRESH_OBJECT;p=intent(&r);assert(p.fresh_object);
    assert(!efs_publication_digest(&p,after)&&memcmp(before,after,sizeof(before)));
    durable_order();ticket_identity();
    puts("publication identity: digest, ticket fields and ordered retirement PASS");
    return 0;
}
