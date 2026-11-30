#!/usr/bin/env python3
"""Source-extracted E7 AVL/queue admission and error diagnostic, not live latency."""
import argparse
import json
from pathlib import Path
from review3_cost_probe import run
from review4_cost_probe import between
ROOT = Path(__file__).resolve().parents[3]

def fixture():
    source = (ROOT/'src/meta/query_disk_incremental.h').read_text()
    disk = (ROOT/'src/meta/query_disk.c').read_text()
    types = between(disk, 'struct disk_link {', '/* One candidate-only accumulator;')
    types += between(source, '#define INCREMENTAL_FULL', 'struct stat_change_range')
    helpers = between(source, 'static unsigned dir_lower(', 'static int inputs_changed(')
    closure = between(source[source.index('aliases_done=query_build_clock();'):],
                      '    for(unsigned next=0;', '    for(unsigned i=0;i<s->count;i++){')
    closure = closure.replace('struct dirty_dir *dir=&s->dirs[next];', 'visits++;struct dirty_dir *dir=&s->dirs[next];')
    return r'''
#define _DEFAULT_SOURCE 1
#include "efs/query_catalog.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
''' + types + r'''
struct incremental { unsigned count,capacity,root,sorted;struct dirty_dir *dirs;
 size_t heap_bytes;struct dirty_dir initial[DIRTY_MAX]; };
struct efs_query_disk { size_t limit,bytes; };
static unsigned visits,lookups,deep;static int fault,bad_mode,fail_malloc;
static void *checked_malloc(size_t bytes){if(fail_malloc){fail_malloc=0;return NULL;}return malloc(bytes);}
#define malloc checked_malloc
static int locate(struct efs_query_disk *d,efs_ino_t ino,struct disk_node *node,uint64_t *at) {
 (void)d;lookups++;if(fault)return fault;memset(node,0,sizeof(*node));
 node->row.ino=ino;node->row.parent=deep?ino-1:EFS_ROOT_INO;node->row.mode=bad_mode?S_IFREG:S_IFDIR;node->row.nlink=1;
 if(at)*at=ino;return EFS_OK;
}
#define efs_telemetry_log(...) ((void)0)
''' + helpers + r'''
static int close_ancestors(struct efs_query_disk *d,struct incremental *s) {
 int rc=0;
''' + closure + r'''
 return rc;
}
static unsigned validate(struct incremental *s,unsigned at,efs_ino_t low,efs_ino_t high) {
 if(!at)return 0;struct dirty_dir *n=&s->dirs[at-1];assert(n->node.row.ino>low && n->node.row.ino<high);
 unsigned a=validate(s,n->left,low,n->node.row.ino),b=validate(s,n->right,n->node.row.ino,high);
 assert(abs((int)a-(int)b)<=1);assert(n->height==1+(a>b?a:b));return n->height;
}
static struct incremental *init(void){struct incremental *s=calloc(1,sizeof(*s));assert(s);s->dirs=s->initial;s->capacity=DIRTY_MAX;return s;}
static void dispose(struct incremental *s){if(s->heap_bytes)free(s->dirs);free(s);}
int main(void){
 const unsigned n=4096;unsigned height=0;
 for(unsigned order=0;order<4;order++){
  struct incremental *s=init();struct efs_query_disk d={.limit=64u<<20};lookups=visits=0;deep=order==3;
  if(deep)assert(!dirty_add(&d,s,n));
  else for(unsigned i=0;i<n;i++){
   unsigned id=order==0?i+1:order==1?n-i:(i*2053)%n+1;
   assert(!dirty_add(&d,s,id));assert(!dirty_add(&d,s,id));assert(!dirty_add(&d,s,id));
   height=validate(s,s->root,0,UINT64_MAX);assert(height<20);
  }
  assert(!close_ancestors(&d,s));assert(s->count==n && visits==n && lookups==n);
  for(unsigned i=0;i<n;i++){assert(s->dirs[i].node.row.ino==i+1);assert(dirty_find(s,i+1)==&s->dirs[i]);}
  dispose(s);
 }
 struct incremental *s=init();struct efs_query_disk d={.limit=SIZE_MAX};deep=0;
 for(unsigned i=1;i<=DIRTY_MAX;i++)assert(!dirty_add(&d,s,i));
 size_t next=2*DIRTY_MAX*sizeof(*s->dirs);d.bytes=17;d.limit=17+next-1;
 assert(dirty_add(&d,s,DIRTY_MAX+1)==INCREMENTAL_FULL);assert(s->count==DIRTY_MAX && !s->heap_bytes && d.bytes==17);
 d.limit++;fail_malloc=1;assert(dirty_add(&d,s,DIRTY_MAX+1)==EFS_ERR_NOMEM);
 assert(!fail_malloc && s->count==DIRTY_MAX && d.bytes==17);
 assert(!dirty_add(&d,s,DIRTY_MAX+1));assert(d.bytes==17+next);
 for(unsigned i=DIRTY_MAX+2;i<=2*DIRTY_MAX;i++)assert(!dirty_add(&d,s,i));
 size_t old=s->heap_bytes;next=2*old;d.limit=d.bytes+next-1;
 assert(dirty_add(&d,s,2*DIRTY_MAX+1)==INCREMENTAL_FULL);d.limit++;
 assert(!dirty_add(&d,s,2*DIRTY_MAX+1));assert(d.bytes==17+next);
 fault=EFS_ERR_IO;assert(dirty_add(&d,s,99999)==EFS_ERR_IO);fault=EFS_ERR_NOT_FOUND;
 assert(dirty_add(&d,s,99999)==INCREMENTAL_FULL);fault=EFS_ERR_NOMEM;
 assert(dirty_add(&d,s,99999)==EFS_ERR_NOMEM);fault=0;
 bad_mode=1;assert(dirty_add(&d,s,99999)==EFS_ERR_PROTO);bad_mode=0;
 assert(dirty_find(s,1));validate(s,s->root,0,UINT64_MAX);dispose(s);
 s=init();d=(struct efs_query_disk){.limit=SIZE_MAX};
 unsigned max=1;while((size_t)max*2*sizeof(*s->dirs)<=DIRTY_HEAP_MAX)max*=2;
 for(unsigned i=1;i<=max;i++)assert(!dirty_add(&d,s,i));
 assert(dirty_add(&d,s,max+1)==INCREMENTAL_FULL);assert(s->count==max);dispose(s);
 printf("{\"orders\":4,\"entries\":4096,\"closure_visits_each\":4096,\"entry_bytes\":%zu,\"inline_entry_bytes\":%zu,\"max_capacity\":%u,\"last_avl_height\":%u,\"budget_error_controls\":true}\n",sizeof(struct dirty_dir),DIRTY_MAX*sizeof(struct dirty_dir),max,height);
 return 0;
}
'''

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    result=run('e7-dirty',fixture(),args.output)
    (args.output/'results.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
