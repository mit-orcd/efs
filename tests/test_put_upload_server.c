/* Actual wire decoder, checksums and durable fence; mock authority and disk. */
#include "../src/server/put_fence.c"
#include "../src/server/put_upload.c"
#include <assert.h>
#include "test_tmpdir.h"
static struct efsd_server server;
static struct efs_export export;
static struct efs_put_ticket expected;
static uint8_t expected_wire[EFS_PUT_TICKET_WIRE_LEN];
static int authority_rc,store_rc,race_fence,stores,authorities,export_refs;
static uint32_t authority_state=EFS_PUT_TICKET_ADMITTED;
static int race_seal;static int rebuild_mode,mark_rc;static unsigned mark_checks;
__thread int efs_tls_path_hint,efs_tls_path_used;
__thread const struct efs_put_first_ctx *efs_tls_put_first_ctx; /* K340 */
__thread uint64_t efs_tls_retire_mark=EFS_RETIRE_MARK_NONE;
uint64_t server_fragment_retire_mark(efs_export_id_t e,efs_ino_t i,uint32_t c,uint32_t f){(void)e;(void)i;(void)c;(void)f;return 17;}
#ifndef K490_OWN_STORE_PROVE /* test_k490_member_mark.c brings its own verdicts */
int server_store_prove(struct efsd_server *s,struct efs_export *ex,struct server_prove_item *it,uint32_t n){(void)s;(void)ex;(void)it;(void)n;return EFS_ERR_IO;} /* K344: not under test here */
int server_raft_host_recovery_mark(const struct efs_meta_degraded *d){(void)d;return EFS_ERR_IO;} /* K490: the member mark test has its own */
#endif
/* K34: 1 = stopping before the PUT, 2 = the stop begins during the store. */
static int stopping;
int server_stop_requested(void){return stopping==1;}
void server_raft_host_submit(const uint8_t *p,uint32_t bytes,struct efs_msg_raft_mkfs_reply *r)
{
 assert(bytes==2+EFS_PUT_TICKET_WIRE_LEN&&p[1]==EFS_MD_REQ_PUT_TICKET_STATUS);
 authorities++;memset(r,0,sizeof(*r));r->rc=authority_rc;r->salt=authority_state;
 if(memcmp(p+2,expected_wire,sizeof(expected_wire)))r->rc=EFS_ERR_PROTO;
 if(race_fence)assert(!server_put_session_fence(&server,expected.id.client_uuid,2));
 /* K133: the collector seals the stream while this PUT reads its authority. */
 if(race_seal)assert(!server_put_stream_seal(&server,expected.id.client_uuid,expected.id.session_epoch,efs_kv_lane_shard(expected.ino,expected.ci%EFS_META_LANES),expected.id.seq));
}
/* W154 rebuild (K13): the degraded mark is the authority. */
int server_raft_host_degraded_check(const uint8_t mark[EFS_REBUILD_MARK_LEN])
{struct efs_meta_degraded d;assert(!server_degraded_mark_decode(mark,&d)&&d.ino==expected.ino);mark_checks++;return mark_rc;}
/* K13: no lane/FileID view RPC per fragment; the ticket is the authority. */
void server_raft_host_writer_view(const struct efs_msg_inode_writer_view *q,struct efs_msg_inode_writer_view_reply *r)
{(void)q;(void)r;assert(0);}
struct efs_export *server_export_acquire_or_create_locked(struct efsd_server *s,efs_export_id_t id)
{assert(s==&server&&id==1);export_refs++;return &export;}
void server_export_put(struct efsd_server *s,struct efs_export *ex)
{assert(s==&server);if(ex){assert(ex==&export&&export_refs==1);export_refs--;}}
static int store(void *ctx,const struct efs_frag_id *id,const uint8_t *data,uint32_t bytes,const uint8_t sum[EFS_SUM_SIZE])
{
 assert(ctx==&server&&id->ino==expected.ino&&id->chunk_generation==expected.object&&id->inode_generation==(rebuild_mode?0u:7u));
 assert(id->fragment_index==0&&bytes==expected.fragment_len&&data[0]==91&&sum[0]==expected.checksums[0][0]);
 /* The entire store must exclude a seal and a retry of this slot. */
 if(!rebuild_mode){
  char gp[EFS_MAX_PATH+80];pthread_rwlock_t *gm;
  assert(!storage_fence_path(&server,expected.id.client_uuid,gp,&gm));
  assert(pthread_rwlock_trywrlock(gm)==EBUSY);
  assert(pthread_mutex_trylock(put_slot_lock(&expected,id->fragment_index))==EBUSY);
 }
 assert(efs_tls_path_hint==-1 && efs_tls_retire_mark==17);stores++;efs_tls_path_used=1;if(stopping==2)stopping=1;return store_rc;
}
void efs_store_nvme_bind(struct efs_store *st,struct efs_nvme_store *ctx,struct efsd_server *s,struct efs_export *ex)
{static const struct efs_store_ops ops={.put=store};(void)ctx;assert(s==&server&&ex==&export);st->ops=&ops;st->ctx=s;}
int main(void)
{
 char root[EFS_TEST_PATH];efs_test_path(root,sizeof(root),"efs-put-upload-XXXXXX");assert(efs_test_mkdtemp(root));
 server.storage_path_count=1;server.id=1;strcpy(server.storage_paths[0],root);pthread_mutex_init(&server.lock,NULL);
 export.id=1;export.chunk_size=EFS_DEFAULT_CHUNK_SIZE;
 struct efs_meta_pub p={.ino=4097,.inode_gen=7,.coding_profile_id=EFS_META_PROFILE_K2F1,.fresh_object=1,.put_fragment_len=EFS_MIN_CHUNK_SIZE/2,.put_member_mask=15};
 p.put_id.client_uuid[0]=1;p.put_id.session_epoch=1;p.put_id.seq=1;p.publication_id=p.put_id;
 p.candidate_gen=efs_meta_candidate_gen(p.put_id.client_uuid,1,1,0,0);
 uint32_t bytes=EFS_PUT_UPLOAD_HEADER_LEN+p.put_fragment_len;uint8_t *frame=malloc(bytes+1);assert(frame);
 memset(frame+EFS_PUT_UPLOAD_HEADER_LEN,91,p.put_fragment_len);
 for(unsigned i=0;i<3;i++){p.ch.nodes[i]=i+1;efs_sum(frame+EFS_PUT_UPLOAD_HEADER_LEN,p.put_fragment_len,p.ch.checksums[i]);}
 assert(!efs_put_ticket_from_pub(&p,&expected));assert(!efs_put_ticket_encode(&expected,expected_wire));
 assert(!efs_put_upload_header(&expected,1,0,frame));uint8_t path=0;
 assert(server_put_upload(&server,frame,bytes-1,&path)==EFS_ERR_INVAL&&path==255&&!stores&&!authorities);
 /* K598: shorter than the header, the header alone, one data byte: refused, each from a block of its own size. */
 const uint32_t shorts[]={0,1,EFS_PUT_UPLOAD_HEADER_LEN-1,EFS_PUT_UPLOAD_HEADER_LEN,EFS_PUT_UPLOAD_HEADER_LEN+1};
 for(unsigned i=0;i<sizeof(shorts)/sizeof(*shorts);i++) {
  uint8_t *cut=malloc(shorts[i]?shorts[i]:1);assert(cut);memcpy(cut,frame,shorts[i]);
  assert(server_put_upload(&server,cut,shorts[i],&path)==EFS_ERR_INVAL&&path==255&&!stores&&!authorities);free(cut);
 }
 assert(server_put_upload(&server,frame,bytes+1,&path)==EFS_ERR_INVAL&&!stores);
 frame[3]=2;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_INVAL&&!stores);frame[3]=1;
 frame[7]=1;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_INVAL&&!stores);frame[7]=0;
 frame[bytes-1]^=1;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_PROTO&&!stores&&!authorities);frame[bytes-1]^=1;
 frame[8+56]^=1;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_PROTO&&!stores);frame[8+56]^=1;
 authority_rc=EFS_ERR_NOT_FOUND;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_NOT_FOUND&&!stores);
 authority_rc=EFS_ERR_IO;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_IO&&!stores);authority_rc=0;
 authority_state=EFS_PUT_TICKET_PUBLISHED;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_STALE&&!stores);
 authority_state=EFS_PUT_TICKET_REJECTED;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_STALE&&!stores);authority_state=1;
 export.chunk_size=EFS_DEFAULT_CHUNK_SIZE*2;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_INVAL&&!stores&&!export_refs&&export.chunk_size==EFS_DEFAULT_CHUNK_SIZE*2);export.chunk_size=EFS_DEFAULT_CHUNK_SIZE;
 store_rc=EFS_ERR_IO;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_IO&&path==255&&stores==1&&!export_refs);
 store_rc=0;assert(!server_put_upload(&server,frame,bytes,&path)&&path==1&&stores==2&&!export_refs);
 assert(!server_put_upload(&server,frame,bytes,&path)&&stores==3); /* exact retry */
 /* K34: a member in orderly stop acknowledges nothing: refused before the
  * ticket read, or stored and still not acknowledged when the stop began
  * during the store. */
 int before=authorities;stopping=1;
 assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_IO&&stores==3&&authorities==before&&path==255);
 assert(efs_put_reply_status(EFS_ERR_IO)==EFS_PUT_CHUNK_ERROR);
 stopping=2;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_IO&&stores==4&&!export_refs);
 stopping=0;
 race_fence=1;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_STALE&&stores==4&&!export_refs);
 race_fence=0;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_STALE&&stores==4);
 /* K133: the PUT path asks the stream floor of the ticket's own lane shard: a ticket above it is stored,
  * one sealed during its authority read (seq <= floor) is refused before any store, and stays refused. */
 p.put_id.session_epoch=2;p.put_id.seq=5;p.publication_id=p.put_id;p.candidate_gen=efs_meta_candidate_gen(p.put_id.client_uuid,2,5,0,0);
 assert(!efs_put_ticket_from_pub(&p,&expected));assert(!efs_put_ticket_encode(&expected,expected_wire));assert(!efs_put_upload_header(&expected,1,0,frame));
 assert(!server_put_upload(&server,frame,bytes,&path)&&stores==5);
 race_seal=1;assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_STALE&&stores==5&&!export_refs);race_seal=0;
 assert(server_put_upload(&server,frame,bytes,&path)==EFS_ERR_STALE&&stores==5);
 {char sc[EFS_MAX_PATH+80];pthread_rwlock_t *sm;assert(!stream_floor_path(&server,expected.id.client_uuid,2,efs_kv_lane_shard(expected.ino,0),sc,&sm));assert(!unlink(sc));*strrchr(sc,'/')=0;assert(!rmdir(sc));}
 /* W154 rebuild of fragment 0 on node 1: the mark, not a ticket, decides. */
 rebuild_mode=1;stores=0;
 struct efs_meta_degraded mark={.ino=expected.ino,.inode_gen=7,.object_gen=expected.object,.chunk_index=0,.lane=0,.missing_mask=1};
 memcpy(mark.nodes,expected.nodes,sizeof(mark.nodes));memcpy(mark.checksums,expected.checksums,sizeof(mark.checksums));
 uint32_t rb=EFS_REBUILD_PUT_HEADER_LEN+expected.fragment_len;uint8_t *rf=malloc(rb);assert(rf);
 efs_put_upload_wr32(rf,1);server_degraded_mark_encode(rf+4,&mark);memset(rf+EFS_REBUILD_PUT_HEADER_LEN,91,expected.fragment_len);
 struct efs_meta_degraded back;assert(!server_degraded_mark_decode(rf+4,&back)&&!memcmp(&back,&mark,sizeof(mark)));
 assert(!server_rebuild_put(&server,rf,rb,&path)&&stores==1&&mark_checks==1&&path==1&&!export_refs);
 assert(!server_rebuild_put_parts(&server,rf,rf+EFS_REBUILD_PUT_HEADER_LEN,expected.fragment_len,&path)&&stores==2&&mark_checks==2&&path==1);
 stores=1;mark_checks=1;
 store_rc=EFS_ERR_BUSY;assert(server_rebuild_put_parts(&server,rf,rf+EFS_REBUILD_PUT_HEADER_LEN,expected.fragment_len,&path)==EFS_ERR_BUSY&&path==255&&efs_tls_retire_mark==EFS_RETIRE_MARK_NONE&&!export_refs);
 stores=1;mark_checks=1;store_rc=0;
 mark_rc=EFS_ERR_NOT_FOUND;assert(server_rebuild_put(&server,rf,rb,&path)==EFS_ERR_STALE&&stores==1);
 mark_rc=EFS_ERR_STALE;assert(server_rebuild_put(&server,rf,rb,&path)==EFS_ERR_STALE&&stores==1);mark_rc=0;
 rf[EFS_REBUILD_PUT_HEADER_LEN]^=1;assert(server_rebuild_put(&server,rf,rb,&path)==EFS_ERR_PROTO&&mark_checks==3);rf[EFS_REBUILD_PUT_HEADER_LEN]^=1;
 mark.missing_mask=2;server_degraded_mark_encode(rf+4,&mark); /* fragment 1 lives on node 2 */
 assert(server_rebuild_put(&server,rf,rb,&path)==EFS_ERR_INVAL&&mark_checks==3);
 mark.missing_mask=3;server_degraded_mark_encode(rf+4,&mark);
 assert(server_rebuild_put(&server,rf,rb,&path)==EFS_ERR_INVAL&&mark_checks==3);
 mark.missing_mask=1;server_degraded_mark_encode(rf+4,&mark);efs_put_upload_wr32(rf,2);
 assert(server_rebuild_put(&server,rf,rb,&path)==EFS_ERR_INVAL);
 free(rf);free(frame);char cert[EFS_MAX_PATH+80];pthread_rwlock_t *mu;assert(!storage_fence_path(&server,expected.id.client_uuid,cert,&mu));assert(!unlink(cert));*strrchr(cert,'/')=0;assert(!rmdir(cert));*strrchr(cert,'/')=0;assert(!rmdir(cert));assert(!rmdir(root));
 puts("ticketed PUT receiver: exact frame/checksum, ADMITTED-only authority without a per-fragment lane view, IO retention, exact retry, revoke-before-store floor and no acknowledgement while stopping (K34) PASS; rebuild PUT authorized only by the exact degraded mark PASS");
}
