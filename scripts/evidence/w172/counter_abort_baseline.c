/* W172 baseline driver: models host_apply before abort invalidation.
 * Run against fc9bfc5c86246ad90ed63b5c632ef54dc193e1ce; exit 1 is the
 * expected defect. Fixed behavior is tested through production host_apply
 * by tests/test_apply_unsupported.py and test_kv_lsm test_apply_counter. */
#include "efs/meta_apply.h"
#include "efs/kv_lsm.h"
#include "kv/kv_lsm_internal.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(int argc,char **argv) {
 assert(argc==2);
 struct efs_kv_lsm_cfg cfg={.sync_mode=EFS_KV_LSM_SYNC};
 struct efs_kv *kv=efs_kv_lsm_open(argv[1],&cfg);assert(kv);
 struct efs_meta_degraded d={.ino=EFS_ROOT_INO,.inode_gen=1,.object_gen=42,.missing_mask=1,.nodes={1,2,3}};
 uint32_t anchor=efs_kv_anchor_shard(efs_kv_lane_shard(d.ino,0));
 uint8_t dk[EFS_KV_KEY_MAX],gk[EFS_KV_KEY_MAX],dv[EFS_META_DEGRADED_VAL],gv[EFS_META_GC_VAL];uint32_t dl=0,gl=0;
 assert(!efs_kv_key_degraded(anchor,d.ino,42,0,0,dk,&dl));
 assert(!efs_kv_key_gc(anchor,d.ino,42,0,0,gk,&gl));
 efs_meta_pack_degraded(dv,&d);efs_meta_pack_gc(gv,d.nodes,3,d.checksums);
 assert(!efs_kv_put(kv,dk,dl,dv,sizeof(dv)) && !efs_kv_put(kv,gk,gl,gv,sizeof(gv)));
 efs_meta_gc_pending_invalidate(anchor);efs_meta_gc_pending_derived(anchor,1);
 efs_meta_degraded_count_invalidate(anchor);efs_meta_degraded_count_derived(anchor,1);
 assert(!efs_kv_lsm_apply_begin(kv));efs_meta_gc_pending_apply_start();
 int outcome=0;assert(!efs_meta_apply_degraded_clear(kv,&d,0,&outcome));
 struct efs_gc_ack_item ack={.ino=d.ino,.gen=42,.frag=2};assert(!efs_meta_apply_gc_ack(kv,&ack,1));
 ((struct kv_lsm *)kv->ctx)->fail_next_batch=1;
 struct efs_kv_item cursor={EFS_KV_PUT,(const uint8_t *)"cursor",6,(const uint8_t *)"1",1};
 assert(efs_kv_lsm_apply_end(kv,&cursor)==EFS_ERR_IO);
 uint32_t len=sizeof(dv);assert(!efs_kv_get(kv,dk,dl,dv,&len));len=sizeof(gv);assert(!efs_kv_get(kv,gk,gl,gv,&len));
 fprintf(stderr,"after real DEGRADED_CLEAR + GC_ACK and failed final commit: rows=1,1 counters=%lld,%lld\n",(long long)efs_meta_degraded_count_peek(anchor),(long long)efs_meta_gc_pending_peek(anchor));
 int bad=efs_meta_degraded_count_peek(anchor)==0 || efs_meta_gc_pending_peek(anchor)==0;
 efs_kv_lsm_close(kv);return bad;
}
