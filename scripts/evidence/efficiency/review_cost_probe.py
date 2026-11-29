"""Source-extracted diagnostic counts; no product acceptance or throughput claims."""
from pathlib import Path
import argparse, hashlib, json, re, subprocess, tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True, help='Untracked output directory for generated fixtures and results')
args = parser.parse_args()
repo = Path(__file__).resolve().parents[3]
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=True)

def function(path, name):
    source = (repo / path).read_text()
    match = re.search(r'^(?:static )?[^\n;{}]*\b' + re.escape(name) + r'\([^;]*?\)\s*\{', source, re.M)
    assert match, (path, name)
    start = source.index('{', match.start())
    depth = 0
    for token in re.finditer(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\x27(?:\\.|[^\x27\\])*\x27|[{}]', source[start:], re.S):
        if token.group() == '{': depth += 1
        elif token.group() == '}':
            depth -= 1
            if not depth: return source[match.start():start+token.end()]
    raise AssertionError(name)

def run_c(name, source, args=(), timeout=3):
    path = out / (name + '.c')
    path.write_text(source)
    with tempfile.TemporaryDirectory(prefix='efs-review-probe-') as tmp:
        binary = Path(tmp) / name
        command = ['cc', '-std=c11', '-O0', '-I'+str(repo/'include'), '-I'+str(repo/'src/server'), str(path), '-pthread', '-o', str(binary)]
        compiled = subprocess.run(command, capture_output=True, text=True)
        (out/(name+'.compile.log')).write_text(compiled.stdout+compiled.stderr)
        assert compiled.returncode == 0, compiled.stderr
        try:
            p = subprocess.run([str(binary), *args], capture_output=True, text=True, timeout=timeout)
            assert p.returncode == 0, (name, p.returncode, p.stderr)
            return {'status':'completed', 'stdout':p.stdout.strip()}
        except subprocess.TimeoutExpired:
            return {'status':'timeout', 'seconds':timeout, 'child_killed_and_waited':True}

aq = (repo/'src/server/append_queue.c').read_text()
assert aq.count('i < EFS_AQ_MAX') == 5
aq = aq.replace('i < EFS_AQ_MAX', 'counted_lt(i, EFS_AQ_MAX)')
aq_source = '''#include "append_queue.h"
#include <stdio.h>
static unsigned long visits;
static int counted_lt(unsigned i,unsigned max){if(i<max){visits++;return 1;}return 0;}
static uint64_t fixed_clock(void){return 100;}
''' + aq + '''
int main(void){struct efs_aq q=EFS_AQ_INIT;unsigned char id[16]={1};q.clock=fixed_clock;
int empty=efs_aq_state(&q,99,id);unsigned long empty_visits=visits;
if(efs_aq_join(&q,7,id))return 2;visits=0;int unrelated=efs_aq_state(&q,99,id);
printf("empty_state=%d empty_visits=%lu unrelated_state=%d unrelated_visits=%lu max_slots=%u\\n",empty,empty_visits,unrelated,visits,EFS_AQ_MAX);return 0;}
'''

packer = (repo/'src/server/packer.c').read_text()
structure = re.search(r'struct pk_file \{.*?\n\};', packer, re.S).group()
names = ['pk_file_cmp','pk_file_ref_cmp','pk_segcount','pk_attempt']
functions = '\n'.join(function('src/server/packer.c',name) for name in names)
functions = functions.replace('qsort(', 'counted_qsort(').replace('memcpy(', 'counted_memcpy(')
functions = functions.replace('tmp[kept++] = *refs[i];', '{ tmp[kept++] = *refs[i]; copy_bytes += sizeof(*tmp); }')
packer_source = '''#define PK_SCAN_MAX 4096
#include "efs/pack_mapping.h"
#include "efs/packed_segment.h"
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static unsigned long sorts,sort_items,copy_bytes;
static void counted_qsort(void *p,size_t n,size_t w,int(*cmp)(const void*,const void*)){sorts++;sort_items+=n;qsort(p,n,w,cmp);}
static void *counted_memcpy(void *a,const void*b,size_t n){copy_bytes+=n;return memcpy(a,b,n);}
''' + structure + '\n' + functions + '''
int main(void){unsigned n=4096;struct pk_file *f=calloc(n,sizeof(*f)),*tmp=calloc(n,sizeof(*tmp));if(!f||!tmp)return 2;
for(unsigned i=0;i<n;i++){f[i].c.ino=i+1;f[i].c.parent=(i*37)%257;f[i].c.size=EFS_PACK_MAX_PAYLOAD;f[i].epoch=i/5;f[i].order=i;}
uint32_t after=0;unsigned selected=pk_attempt(f,n,1,tmp,&after);
printf("input=%u selected=%u after=%u sort_calls=%lu sorted_items=%lu gather_and_copy_bytes=%lu row_bytes=%zu\\n",n,selected,after,sorts,sort_items,copy_bytes,sizeof(*f));free(f);free(tmp);return 0;}
'''

growth = function('src/kv/kv_snap.c','col_grow_a')
growth_source = '''#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#define EFS_OK 0
#define EFS_ERR_NOMEM 1
struct collect{uint8_t *arena;uint32_t alen,acap;};
static void *no_alloc(void*p,size_t n){(void)p;printf("allocator_reached=%zu\\n",n);fflush(stdout);return NULL;}
#define realloc no_alloc
''' + growth + '''
int main(int argc,char**argv){(void)argv;struct collect c={0};c.acap=argc>1?0x80000000u:4096u;c.alen=c.acap;
int rc=col_grow_a(&c,1);printf("rc=%d\\n",rc);return 0;}
'''

result={'source':subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip(),
        'append_queue':run_c('append_queue_count',aq_source),
        'packer':run_c('packer_sort_count',packer_source),
        'growth_control':run_c('growth_boundary',growth_source),
        'growth_2gib_boundary':run_c('growth_boundary',growth_source,('boundary',),timeout=.5),
        'scope':'Extracted production functions; queue/packer loop/call instrumentation only. Synthetic capacity boundary state for growth, allocation stub, no 2GiB allocation or live cluster. This diagnostic does not modify product source; these counts are not acceptance or live performance results.'}
result['source_hashes']={p:hashlib.sha256((repo/p).read_bytes()).hexdigest() for p in ['src/server/append_queue.c','src/server/append_queue.h','src/server/packer.c','src/kv/kv_snap.c']}
(out/'probe-results.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))

# The four formats now use a shared private integer-codec header.
header = 'src/common/record_endian.h'
consumers = ['src/common/frag_record.c','src/common/packed_segment.c',
             'src/common/pack_ledger.c','src/meta/pack_mapping.c']
shared = {'helper':header, 'sha256':hashlib.sha256((repo/header).read_bytes()).hexdigest(),
          'consumers':[]}
for path in consumers:
    source = (repo/path).read_text()
    shared['consumers'].append({'source':path,
        'sha256':hashlib.sha256(source.encode()).hexdigest(),
        'includes_shared_helper':'record_endian.h"' in source,
        'local_put_get_remaining':bool(re.search(r'\b(?:put|get)\s*\(',source)),
        'used_helpers':sorted(set(re.findall(r'efs_record_(?:put|get)_be(?:16|32|64)',source)))})
(out/'shared-codecs.json').write_text(json.dumps(shared,indent=2)+'\n')
print('Shared codec consumers:', len(shared['consumers']))
