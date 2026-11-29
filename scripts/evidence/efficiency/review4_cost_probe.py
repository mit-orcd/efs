#!/usr/bin/env python3
"""Read-only review diagnostics; source-extracted counts, not a latency gate."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess

from review3_cost_probe import run

ROOT = Path(__file__).resolve().parents[3]


def between(text, first, after):
    start = text.index(first)
    return text[start:text.index(after, start)]


def dirty_probe():
    source = (ROOT / 'src/meta/query_disk_incremental.h').read_text()
    disk = (ROOT / 'src/meta/query_disk.c').read_text()
    types = between(disk, 'struct disk_link {', '/* One candidate-only accumulator;')
    types += between(source, '#define INCREMENTAL_FULL', 'struct stat_change_range')
    helpers = between(source, 'static unsigned dir_lower(', 'static int inputs_changed(')
    closure = between(source[source.index('aliases_done=query_build_clock();'):],
                      '    while(!rc){', '    for(unsigned i=0;i<s->count;i++){')
    assert closure.count('!s->dirs[i].done') == 1
    closure = closure.replace('!s->dirs[i].done', '(checks++,!s->dirs[i].done)')
    return r'''
#define _DEFAULT_SOURCE 1
#include "efs/query_catalog.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
''' + types + r'''
/* Actual dirty-entry layout; only helper-used control fields are represented.
 * No real query catalog, disk I/O, global scratch admission or publication. */
struct incremental { unsigned count,capacity; struct dirty_dir *dirs;
                     size_t heap_bytes; struct dirty_dir initial[DIRTY_MAX]; };
struct efs_query_disk { size_t limit,bytes; };
static unsigned long long checks,moved,copied,lookups;
static int locate(struct efs_query_disk *d,efs_ino_t ino,struct disk_node *node,uint64_t *at) {
    (void)d; lookups++; memset(node,0,sizeof(*node));
    node->row.ino=ino;node->row.parent=EFS_ROOT_INO;node->row.mode=S_IFDIR;node->row.nlink=1;
    if(at)*at=ino;return EFS_OK;
}
static void *count_move(void *to,const void *from,size_t n) { moved+=n;return memmove(to,from,n); }
static void *count_copy(void *to,const void *from,size_t n) { copied+=n;return memcpy(to,from,n); }
#undef memmove
#undef memcpy
#define memmove count_move
#define memcpy count_copy
#define efs_telemetry_log(...) ((void)0)
''' + helpers + r'''
#undef memmove
#undef memcpy
static int close_ancestors(struct efs_query_disk *d,struct incremental *s) {
    int rc=EFS_OK;
''' + closure + r'''
    return rc;
}
int main(void) {
    assert(EFS_ROOT_INO==1);const unsigned sizes[]={16,1024,4096};printf("[");
    for(unsigned c=0;c<3;c++)for(unsigned reverse=0;reverse<2;reverse++) {
        unsigned n=sizes[c];struct incremental *s=calloc(1,sizeof(*s));assert(s);
        struct efs_query_disk d={.limit=64u<<20};s->dirs=s->initial;s->capacity=DIRTY_MAX;
        moved=copied=checks=lookups=0;
        for(unsigned i=0;i<n;i++)assert(dirty_add(&d,s,reverse?n-i:i+1)==EFS_OK);
        assert(s->count==n);assert(moved==(reverse?(unsigned long long)n*(n-1)/2*sizeof(*s->dirs):0));
        for(unsigned i=1;i<=n;i++)assert(dirty_find(s,i)->node.row.ino==i);
        assert(close_ancestors(&d,s)==EFS_OK);assert(checks==(unsigned long long)n*(n+3)/2);
        assert(lookups==n);for(unsigned i=0;i<n;i++)assert(s->dirs[i].done);
        printf("%s{\"n\":%u,\"order\":\"%s\",\"entry_bytes\":%zu,\"insert_memmove_bytes\":%llu,\"growth_memcpy_bytes\":%llu,\"ancestor_done_checks\":%llu,\"locate_calls\":%llu}",
            c||reverse?",":"",n,reverse?"descending":"ascending",sizeof(*s->dirs),moved,copied,checks,lookups);
        if(s->heap_bytes)free(s->dirs);free(s);
    }
    puts("]");return 0;
}
'''


def codec_probe():
    helpers = []
    for tag in ('lock', 'sess', 'txn', 'ns'):
        source = (ROOT / f'src/sim/sim_{tag}.c').read_text()
        end = {'lock': 'static int pack_lock', 'sess': 'static int pack_hdr',
               'txn': 'static int raft2_apply', 'ns': 'static int prep_add'}[tag]
        helper = between(source, 'static void wr64(', end)
        helpers.append(helper.replace('wr64', tag + '_wr64').replace('rd64', tag + '_rd64'))
    return r'''
#include "efs/byteorder.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
''' + '\n'.join(helpers) + r'''
int main(void) {
    const uint64_t values[]={0,1,UINT64_MAX,UINT64_C(0x0123456789abcdef),UINT64_C(0x8000000000000000)};
    void (*writers[])(uint8_t *,uint64_t)={lock_wr64,sess_wr64,txn_wr64,ns_wr64,efs_store_be64};
    uint64_t (*readers[])(const uint8_t *)={lock_rd64,sess_rd64,txn_rd64,efs_load_be64};
    for(unsigned v=0;v<5;v++)for(unsigned off=0;off<8;off++) {
        uint8_t oracle[24];memset(oracle,0x5a,sizeof(oracle));
        for(unsigned b=0;b<8;b++)oracle[off+b]=(uint8_t)(values[v]>>(56-b*8));
        for(unsigned w=0;w<5;w++) {
            uint8_t actual[24];memset(actual,0x5a,sizeof(actual));writers[w](actual+off,values[v]);
            assert(!memcmp(actual,oracle,sizeof(actual)));
            for(unsigned r=0;r<4;r++)assert(readers[r](actual+off)==values[v]);
        }
    }
    puts("{\"value_offset_cases\":40,\"local_writers\":4,\"local_readers\":3,\"writer_checks_including_shared\":200,\"reader_checks_including_shared\":800}");
    return 0;
}
'''


def docs_probe():
    path = ROOT / 'docs/status/README.md'
    text = path.read_text()
    ancestor = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', 'acc5047f0', 'HEAD'])
    assert ancestor.returncode in (0, 1)
    return {'status_index_lines': len(text.splitlines()), 'status_index_words': len(text.split()),
            'r3_landing_entry': next(line for line in text.splitlines() if line.startswith('[R3 renamed-file')),
            'r3_fix_is_ancestor': ancestor.returncode == 0,
            'k174_state': next(line for line in (ROOT / 'docs/status/k/K174.md').read_text().splitlines() if line.startswith('- State:'))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    inputs = ['src/meta/query_disk.c', 'src/meta/query_disk_incremental.h', 'include/efs/query_catalog.h',
              'include/efs/metadata.h', 'include/efs/byteorder.h', 'docs/status/README.md', 'docs/status/k/K174.md',
              *[f'src/sim/sim_{tag}.c' for tag in ('lock', 'sess', 'txn', 'ns')],
              'scripts/evidence/efficiency/review3_cost_probe.py', 'scripts/evidence/efficiency/review4_cost_probe.py']
    report = {'source': subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
              'platform': platform.platform(), 'python': platform.python_version(),
              'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in inputs},
              'limitation': 'Synthetic source-extracted helper counts and byte equivalence; no live performance or full product qualification.'}
    for name, factory in [('dirty-directories', dirty_probe), ('sim-codecs', codec_probe)]:
        report[name] = run(name, factory(), output)
        (output / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    report['documentation'] = docs_probe()
    (output / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
