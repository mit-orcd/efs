#!/usr/bin/env python3
"""D5 source-extracted operation codecs; dependency stubs are not live integration."""
from pathlib import Path
import re
import tempfile
from test_sim_be64 import ROOT, function, run

SOURCES = {n: (ROOT / ('src/sim/sim_' + n + '.c')).read_text()
           for n in ('lock', 'sess', 'txn', 'ns')}
HEADER = r'''
#include "sim_internal.h"
#include "efs/byteorder.h"
#include "efs/lock.h"
#include "efs/session.h"
#include "efs/kv_key.h"
#include "efs/meta_cmd.h"
#include "efs/txn.h"
#include <assert.h>
#include <string.h>
#define CMD_MAX 64
#define CMD_PREPARE 5
#define NS_PREP_MAX 16
static uint8_t captured[64];
static unsigned captured_len;
static int fail_read;
static int propose_sess(struct efs_sim *s, uint32_t sh, const uint8_t *p, uint32_t n) {
    (void)s; (void)sh; assert(n <= sizeof(captured));
    memcpy(captured,p,n); captured_len=n; return EFS_OK;
}
int sim_txn_read_kv(struct efs_sim *s, uint32_t sh, struct efs_kv **kv) {
    (void)s; (void)sh; *kv=(struct efs_kv *)&captured; return fail_read ? EFS_ERR_IO : EFS_OK;
}
int efs_kv_key_pver(uint32_t sh, efs_ino_t ino, uint8_t *k, uint32_t *n) {
    (void)sh; (void)ino; k[0]=42; *n=1; return EFS_OK;
}
int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *k, uint32_t n, uint64_t *v) {
    (void)kv; assert(n==1 && k[0]==42); *v=7; return EFS_OK;
}
int sim_txn_parts_add(struct efs_txn_parts *p, uint32_t sh) {
    p->n=1; p->shard[0]=sh; return EFS_OK;
}
void efs_txn_encode_reduce(uint8_t p[EFS_TXN_REDUCE_WIRE], const struct efs_txn_reduce *r) { (void)p; (void)r; }
static void oracle(uint8_t *p, uint64_t v) {
    for (unsigned i=0;i<8;i++) p[i]=(uint8_t)(v>>(56-8*i));
}
'''
MAIN = r'''
int main(void) {
    const uint64_t values[]={0,1,UINT64_MAX,UINT64_C(0x8000000000000000),UINT64_C(0x0123456789abcdef)};
    struct efs_sim sim={0};
    for (unsigned vi=0;vi<5;vi++) for (unsigned off=0;off<8;off++) {
        uint64_t v=values[vi]; uint8_t buf[96], expected[96], key=42;
        struct efs_lock_req r={0}, decoded;
        uint32_t n=0;
        r.ino=r.generation=r.start=r.end=r.owner.id=v;
        memset(buf,0xa5,sizeof(buf)); memcpy(expected,buf,sizeof(buf));
        expected[off]=EFS_MD_CMD_LOCK; expected[off+1]=EFS_MD_LOCK_GRANT;
        const unsigned fields[]={2,10,20,28,37};
        for(unsigned i=0;i<5;i++) oracle(expected+off+fields[i],v);
        expected[off+18]=expected[off+19]=expected[off+36]=0;
        memset(expected+off+45,0,EFS_OPID_UUID_LEN+4);
        assert(pack_lock(buf+off,&n,EFS_MD_LOCK_GRANT,&r)==EFS_OK);
        assert(n==65 && memcmp(buf,expected,sizeof(buf))==0);
        assert(unpack_lock(expected+off,n,&decoded)==EFS_OK);
        assert(decoded.ino==v && decoded.generation==v && decoded.start==v && decoded.end==v && decoded.owner.id==v);
        assert(unpack_lock(expected+off,n-1,&decoded)==EFS_ERR_PROTO);
        struct efs_txid t={0}; struct efs_txn_parts parts={0}; parts.n=1;
        memset(buf,0xa5,sizeof(buf)); memcpy(expected,buf,sizeof(buf));
        memset(expected+off,0,26); expected[off]=CMD_PREPARE; expected[off+1]=EFS_TXN_GUARD;
        expected[off+18]=1; expected[off+24]=1; expected[off+25]=42;
        oracle(expected+off+26,v);
        assert(pack_prep(buf+off,EFS_TXN_GUARD,&t,&parts,&key,1,v,0,NULL,0,NULL)==34);
        assert(memcmp(buf,expected,sizeof(buf))==0);
        if(v) {
            assert(efs_sim_reclaim(&sim,v)==EFS_OK); assert(captured_len==26);
            uint8_t want[26]={EFS_MD_CMD_SESSION,EFS_MD_SESS_RECLAIM}; oracle(want+18,v);
            assert(memcmp(captured,want,26)==0);
        } else assert(efs_sim_reclaim(&sim,0)==EFS_ERR_INVAL);
        struct ns_prep prep[NS_PREP_MAX]; int count=0;
        assert(pver_bump(&sim,1,v,prep,&count,&parts)==EFS_OK && count==1);
        uint8_t want[8]; oracle(want,v);
        assert(prep[0].vlen==8 && prep[0].expected==7 && memcmp(prep[0].val,want,8)==0);
        fail_read=1; count=0;
        assert(pver_bump(&sim,1,v,prep,&count,&parts)==EFS_ERR_IO && count==0); fail_read=0;
    }
    return 0;
}
'''

def source():
    ns=SOURCES['ns']; struct=ns[ns.index('struct ns_prep {'):ns.index('};')+3]
    return (HEADER+struct+function(SOURCES['lock'],'pack_lock')+function(SOURCES['lock'],'unpack_lock')+
            function(SOURCES['sess'],'pack_hdr')+function(SOURCES['sess'],'efs_sim_reclaim')+
            function(SOURCES['txn'],'pack_prep')+function(ns,'prep_add')+function(ns,'pver_bump')+MAIN)

if __name__=='__main__':
    for s in SOURCES.values():
        assert not re.search(r'\b(?:wr64|rd64)\s*\(',s)
        assert '"efs/byteorder.h"' in s
    with tempfile.TemporaryDirectory(prefix='efs-sim-d5-') as tmp:
        directory=Path(tmp); s=source(); run(s,directory,'d5-call-sites')
        for label,old,new in (
            ('lock-write-offset','efs_store_be64(out + 37, r->owner.id)','efs_store_be64(out + 36, r->owner.id)'),
            ('lock-read-offset','efs_load_be64(cmd + 37)','efs_load_be64(cmd + 36)'),
            ('txn-width','efs_store_be64(out + n, expected)','efs_store_be32(out + n, (uint32_t)expected)'),
            ('session-offset','efs_store_be64(cmd + n, ino)','efs_store_be64(cmd + n - 1, ino)'),
            ('namespace-width','efs_store_be64(v, new_ver)','efs_store_be32(v, (uint32_t)new_ver)')):
            mutant=s.replace(old,new); assert mutant!=s,label
            run(mutant,directory,label,expected_pass=False)
