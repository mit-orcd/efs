#!/usr/bin/env python3
"""E3: source-extracted prefix equivalence and bounded row movement, with mutants."""
from pathlib import Path
import argparse, os, re, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap
p = argparse.ArgumentParser()
p.add_argument('--source', type=Path, help='packer.c to test (e.g. exported baseline)')
a = p.parse_args()
root = Path(__file__).resolve().parents[1]
s = (a.source or root / 'src/server/packer.c').read_text()
block = s[s.index('/* BEGIN pk_dedupe'):s.index('/* Whether the group goes straight on')]
pre = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#define PK_SCAN_MAX 4096
#include "efs/pack_mapping.h"
#include "efs/packed_segment.h"
STRUCTURE
static size_t sorts, row_sorts, copied;
static void counted_sort(void*p,size_t n,size_t w,int(*cmp)(const void*,const void*)) {
    sorts++; if(w==sizeof(struct pk_file))row_sorts+=n; qsort(p,n,w,cmp);
}
static void *counted_copy(void*a,const void*b,size_t n) {copied+=n;return memcpy(a,b,n);}
'''
pre = pre.replace('STRUCTURE', re.search(r'struct pk_file \{.*?\n\};', s, re.S).group())
post = r'''
static uint32_t reference(struct pk_file *f,uint32_t n,uint32_t cap,struct pk_file *tmp,uint32_t *after) {
    uint32_t lo=0,hi=n,mid=n;
    while(lo<hi) {
        memcpy(tmp,f,(size_t)mid*sizeof(*tmp));qsort(tmp,mid,sizeof(*tmp),pk_file_cmp);
        uint32_t segs=0,i=0;
        while(i<mid) {uint32_t j=i,used=EFS_PACK_HEADER_BYTES+EFS_HASH_SIZE;
            while(j<mid && j-i<EFS_PACK_MAX_RECORDS && used+EFS_PACK_RECORD_BYTES+tmp[j].c.size<=EFS_SEGMENT_MAX_SIZE) {used+=EFS_PACK_RECORD_BYTES+tmp[j].c.size;j++;}
            i=j>i?j:i+1;segs++;
        }
        if(segs<=cap)lo=mid;else hi=mid-1;mid=lo+(hi-lo+1)/2;
    }
    *after=lo<n?f[lo].order:UINT32_MAX;qsort(f,lo,sizeof(*f),pk_file_cmp);return lo;
}
int main(void) {
    static struct pk_file f[4096],g[4096],tmp[4096],ref[4096];
    for(unsigned trial=0;trial<180;trial++) {
        uint32_t n=trial==0?0:trial<=2?4096:trial<7?50:1+(trial*67)%151;
        for(uint32_t i=0;i<n;i++) {
            memset(&f[i],0,sizeof(f[i]));f[i].c.ino=i+1;f[i].c.parent=(i*37+trial)%19;
            f[i].c.size=trial==1?16384:trial==2?0:trial==3?4096:(i*1793+trial*947)%16385;
            f[i].epoch=i/29;f[i].order=3*i+7;
            if(trial==4 && i%3==0 && i)f[i].c.ino=i; /* duplicate candidates, caller dedupes */
        }
        n=pk_dedupe(f,n);qsort(f,n,sizeof(*f),pk_order_cmp);
        memcpy(g,f,n*sizeof(*f));
        uint32_t cap=trial==1?1:trial==2?32:trial==5?0:1+trial%4,after,expected;
        uint32_t want=reference(g,n,cap,ref,&expected);
        sorts=row_sorts=copied=0;
        uint32_t got=pk_attempt(f,n,cap,tmp,&after);
        assert(got==want && after==expected);
        assert(!memcmp(f,g,got*sizeof(*f)));
        /* Every possible early bucket stop, including all failed: exact resume cursor. */
        for(uint32_t stop=0;stop<=got;stop++) {
            uint32_t cursor=expected;
            for(uint32_t i=stop;i<got;i++)if(g[i].order<cursor)cursor=g[i].order;
            assert(pk_resume_at(f,stop,got,after)==cursor);
        }
        assert(sorts<=1 && !row_sorts && copied<=2*(size_t)got*sizeof(*f));
        if(trial==1)printf("4096 rows: selected=%u after=%u sorts=%zu full_row_sorts=%zu row_copy_bytes=%zu row_bytes=%zu\n",got,after,sorts,row_sorts,copied,sizeof(*f));
    }
    puts("pack attempt equivalence/cost PASS");return 0;
}
'''
def run(b, ok, label):
    b=b.replace('qsort(', 'counted_sort(').replace('memcpy(', 'counted_copy(')
    # Include row assignment traffic in the same byte counter.
    b=b.replace('tmp[kept++] = *refs[i];', '{ tmp[kept++] = *refs[i]; copied += sizeof(*tmp); }')
    with tempfile.TemporaryDirectory(prefix='efs-pack-attempt-') as d:
        c=Path(d)/'t.c'; x=Path(d)/'t'; c.write_text(pre+b+post)
        subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+['-std=gnu11','-O1','-Wall','-Wno-unused-function','-I'+str(root/'include'),'-o',str(x),str(c)],check=True)
        r=subprocess.run(wrap()+[str(x)],capture_output=True,text=True)
        assert (r.returncode==0)==ok, f'{label}: rc={r.returncode}\n{r.stdout}{r.stderr}'
        print(label+': '+('PASS' if ok else 'killed'),r.stdout.strip())
run(block,True,'source')
if not a.source:
    assert 'if ((size_t)(refs[i] - files) < lo)' in block
    run(block.replace('if ((size_t)(refs[i] - files) < lo)', 'if (i < lo)'),False,'sorted-prefix mutant')
    needle='qsort(refs, n, sizeof(*refs), pk_file_ref_cmp);'
    assert needle in block
    run(block.replace(needle,needle+needle),False,'repeat-sort mutant')
