#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "efs/txn.h"
#include "efs/meta_apply.h"
#include "efs/byteorder.h"
#include "efs/protocol.h"

static inline void be64(uint8_t *p, uint64_t v) { efs_store_be64(p,v); }
#include "callbacks.inc"

enum { ROWS=64, BLOCKS=128, REPEATS=19, ROUNDS=256 };
struct row { uint8_t key[24]; uint8_t val[17+4*EFS_TXN_MAX_PART+EFS_PUB_STAGE_LEN]; uint32_t size; };
static struct row rows[BLOCKS][ROWS];
static struct efs_txid target={{0x3e,39,1}};
static volatile unsigned sink;
typedef int (*cb)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t);

static uint32_t random_u32(uint32_t *s)
{
    *s ^= *s<<13; *s ^= *s>>17; *s ^= *s<<5;
    return *s;
}
static void make_rows(unsigned foreign)
{
    uint32_t random=0x710271;
    for(unsigned b=0;b<BLOCKS;b++){
        unsigned order[ROWS];
        for(unsigned i=0;i<ROWS;i++) order[i]=i;
        for(unsigned i=ROWS-1;i>0;i--){
            unsigned j=random_u32(&random)%(i+1), tmp=order[i];
            order[i]=order[j];order[j]=tmp;
        }
        for(unsigned i=0;i<ROWS;i++){
            struct row *r=&rows[b][i];
            struct efs_txid owner=target;
            struct efs_txn_parts parts={.n=4,.shard={1,19,22,25}};
            if(order[i]<foreign) {owner.bytes[0]^=1;owner.bytes[15]=(uint8_t)i;}
            struct efs_meta_pub p={0};
            p.ino=4097+b;p.inode_gen=1;p.chunk_index=i;p.ticketed=1;p.lane_local=1;
            p.put_id.session_epoch=1;p.put_id.seq=i+100;p.candidate_gen=i+1;
            p.put_id.client_uuid[0]=1;
            r->key[2]=EFS_KV_KIND_PUB_STAGE;
            efs_store_be64(r->key+3,p.ino);efs_store_be64(r->key+11,p.inode_gen);
            r->key[19]=(uint8_t)(i%EFS_META_LANES);
            efs_store_be32(r->key+20,i);
            int h=efs_txn_record_head_pack(r->val,sizeof(r->val),&owner,&parts);
            assert(h==33);
            assert(!efs_meta_pub_stage_encode(&p,&p.put_id,r->val+h));
            r->size=h+EFS_PUB_STAGE_LEN;
        }
    }
}
static void check(unsigned foreign)
{
    for(unsigned b=0;b<BLOCKS;b++){
        struct pub_stage_scan stock={.t=target}, proposer={.t=target};
        for(unsigned i=0;i<ROWS;i++){
            const struct row *r=&rows[b][i];
            int a=pub_stage_scan_cb(&stock,r->key,sizeof(r->key),r->val,r->size);
            int c=foreign_first_cb(&proposer,r->key,sizeof(r->key),r->val,r->size);
            assert(a==0 && c==a);
        }
        assert(!stock.overflow && !proposer.overflow);
        assert(stock.n==ROWS-foreign && proposer.n==stock.n);
        assert(!memcmp(stock.keys,proposer.keys,stock.n*sizeof(stock.keys[0])));
        assert(!memcmp(stock.pay,proposer.pay,stock.n*sizeof(stock.pay[0])));
    }
}
static uint64_t ns(void)
{
    struct timespec t;
    assert(!clock_gettime(CLOCK_MONOTONIC,&t));
    return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
}
__attribute__((noinline)) static double measure(cb callback, unsigned start)
{
    struct pub_stage_scan selected;
    selected.t=target;
    selected.pins=0;
    unsigned check=0;
    uint64_t begin=ns();
    for(unsigned r=0;r<ROUNDS;r++){
        for(unsigned b=0;b<BLOCKS;b++){
            const struct row *block=rows[(b+start)%BLOCKS];
            selected.n=0;selected.overflow=0;
            for(unsigned i=0;i<ROWS;i++){
                const struct row *row=&block[i];
                callback(&selected,row->key,sizeof(row->key),row->val,row->size);
            }
            check+=selected.n;
            if(selected.n) check+=selected.pay[selected.n-1][9];
        }
    }
    uint64_t elapsed=ns()-begin;
    sink=check;
    return (double)elapsed/(ROUNDS*BLOCKS*ROWS);
}
int main(void)
{
    const unsigned mixes[]={0,16,32,48,60,64};
    puts("foreign_per_64,repeat,first,stock_ns,candidate_ns");
    for(unsigned m=0;m<sizeof(mixes)/sizeof(mixes[0]);m++){
        make_rows(mixes[m]);check(mixes[m]);
        measure(pub_stage_scan_cb,0);measure(foreign_first_cb,0);
        for(unsigned r=0;r<REPEATS;r++){
            unsigned start=r*7%BLOCKS;
            double a,b;
            if(r%2){b=measure(foreign_first_cb,start);a=measure(pub_stage_scan_cb,start);}
            else{a=measure(pub_stage_scan_cb,start);b=measure(foreign_first_cb,start);}
            printf("%u,%u,%s,%.6f,%.6f\n",mixes[m],r,r%2?"candidate":"stock",a,b);
        }
    }
}
