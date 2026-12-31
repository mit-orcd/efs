#!/usr/bin/env python3
"""Compare the L1 predecessor search with a linear reference across key ranges."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
source = r'''
#include "kv_lsm_internal.h"
#include <assert.h>
#include "kv_candidates.h"

struct kv_seg { uint8_t key[4]; };
static unsigned calls, max_calls;
static int unavailable;
int kv_seg_first_key(struct kv_seg *s, const uint8_t **key, uint32_t *len)
{
    calls++;
    if (unavailable) return EFS_ERR_NOT_FOUND;
    *key=s->key;
    *len=sizeof s->key;
    return EFS_OK;
}

static void check(struct kv_lsm *l, uint8_t *key, unsigned len)
{
    unsigned first=0;
    for (unsigned i=0; i<l->n_l1; ++i) {
        if (kv_key_cmp(l->l1[i].seg->key, 4, key, len)>0) break;
        first=i;
    }
    struct kv_candidates found;
    calls=0;
    kv_candidates_init(l, &found, key, len, key, len, 1, 0);
    if (calls>max_calls) max_calls=calls;
    assert(found.first1==first && found.end1==first+1);
    unsigned idx=kv_candidates_next(l,&found);
    const struct seg_slot *s=&l->l1[first];
    int r=kv_key_range(key,len);
    assert(idx==((!found.indexed || (s->rlo<=r && r<=s->rhi)) ? first : l->n_l1));
    assert(kv_candidates_next(l,&found)==l->n_l1);
}

int main(void)
{
    struct kv_lsm l={0};
    struct seg_slot slots[1024]={0};
    struct kv_seg rows[1024];
    l.l1=slots;
    assert(!pthread_mutex_init(&l.cand_mu,NULL));
    for (unsigned range=0; range<511; ++range) {
        if (range%5==4) continue; /* gaps covered by the previous segment */
        for (unsigned sub=1; sub<=2; ++sub) {
            unsigned i=l.n_l1++;
            struct kv_seg row={{range<256 ? 0 : range-255,
                                range<256 ? range : 0, sub, 0}};
            rows[i]=row;
            slots[i].seg=&rows[i];
            slots[i].rlo=slots[i].rhi=kv_key_range(row.key,4);
            if (i && slots[i-1].rhi+1 < slots[i].rlo)
                slots[i-1].rhi=slots[i].rlo-1;
        }
    }
    for (unsigned r=0;r<511;r++) {
        uint8_t key[]={r<256?0:r-255,r<256?r:0,0,0,0};
        for (unsigned s=0;s<4;s++) {
            key[2]=s;
            for (unsigned len=1;len<=5;len++) check(&l,key,len);
        }
    }
    printf("maximum first keys read for one seek: %u\n",max_calls);
    fflush(stdout);
    assert(max_calls<=2);
    /* Unknown ranges take the first-key path. A missing bound leaves
     * the full interval for the segment iterator. */
    l.l1[l.n_l1/2].rlo=-1;
    l.candidate_valid=0;
    uint8_t k[]={42,0,1,0};
    check(&l,k,sizeof k);
    unavailable=1;
    struct kv_candidates c;
    kv_candidates_init(&l,&c,k,sizeof k,k,sizeof k,1,0);
    assert(!c.first1 && c.end1==l.n_l1);
    free(l.candidate_bits);
    assert(!pthread_mutex_destroy(&l.cand_mu));
}
'''
with tempfile.TemporaryDirectory(prefix='efs-kv-l1-') as tmp:
    c, exe = Path(tmp)/'search.c', Path(tmp)/'search'
    c.write_text(source)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', '-pthread',
        '-I'+str(root/'include'), '-I'+str(root/'src/kv'), str(c), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(20))
