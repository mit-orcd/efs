#!/usr/bin/env python3
"""Read-only source-extracted operation counts; not a product performance gate."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]


def function(text, signature):
    start = text.index(signature)
    return text[start:text.index('\n}', start) + 2]


def run(name, code, output):
    (output / (name + '.c')).write_text(code)
    with tempfile.TemporaryDirectory(prefix='efs-review3-') as scratch:
        src = Path(scratch) / 'probe.c'
        binary = Path(scratch) / 'probe'
        src.write_text(code)
        command = [*shlex.split(os.environ.get('CC', 'cc')), '-std=c11', '-O0',
                   '-Wall', '-Wextra', '-Werror', '-I' + str(ROOT / 'include'),
                   str(src), '-pthread', '-o', str(binary)]
        compiled = subprocess.run(command, text=True, capture_output=True)
        (output / (name + '.compile.log')).write_text(compiled.stdout + compiled.stderr)
        compiled.check_returncode()
        result = subprocess.run([str(binary)], text=True, capture_output=True, timeout=10)
        (output / (name + '.stdout')).write_text(result.stdout)
        (output / (name + '.stderr')).write_text(result.stderr)
        result.check_returncode()
        return {'compile': command, 'result': json.loads(result.stdout), 'rc': result.returncode}


def path_probe():
    source = (ROOT / 'src/meta/query_disk.c').read_text()
    helper = function(source, 'int efs_query_disk_path(')
    return r'''
#include "efs/name_index.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
/* Only the count field is read by the extracted helper. Real name-entry type;
 * synthetic ancestor lookup, no disk I/O or production catalog construction. */
struct efs_query_disk { uint64_t count; };
static unsigned long long links, moves, moved, copied;
static int efs_query_disk_link(const struct efs_query_disk *d, efs_ino_t ino,
                               struct efs_name_entry *e) {
    (void)d; links++; if (ino <= 1) return EFS_ERR_NOT_FOUND;
    memset(e, 0, sizeof(*e)); e->parent = ino - 1; strcpy(e->name, "a");
    return EFS_OK;
}
static void *count_move(void *to, const void *from, size_t n) {
    moves++; moved += n; return memmove(to, from, n);
}
static void *count_copy(void *to, const void *from, size_t n) {
    copied += n; return memcpy(to, from, n);
}
#undef memmove
#undef memcpy
#define memmove count_move
#define memcpy count_copy
''' + helper + r'''
#undef memmove
#undef memcpy
int main(void) {
    const unsigned depths[] = {1,16,64,1024,EFS_MAX_PATH/2};
    printf("[");
    for (unsigned c=0;c<sizeof(depths)/sizeof(depths[0]);c++) {
        unsigned depth=depths[c]; struct efs_query_disk d={.count=depth+1};
        char storage[EFS_MAX_PATH+2]; memset(storage,0x5a,sizeof(storage));
        links=moves=moved=copied=0;
        assert(efs_query_disk_path(&d,depth+1,1,storage+1,EFS_MAX_PATH)==EFS_OK);
        assert(strlen(storage+1)==2*depth-1 && storage[0]==0x5a && storage[EFS_MAX_PATH+1]==0x5a);
        for(unsigned i=0;i<2*depth-1;i++)assert(storage[i+1]==(i%2?'/':'a'));
        assert(links==depth && moves==depth && moved==1ULL+depth*(depth-1ULL) && copied==depth);
        printf("%s{\"depth\":%u,\"output_bytes_with_nul\":%u,\"ancestor_lookups\":%llu,\"memmove_calls\":%llu,\"memmove_bytes\":%llu,\"memcpy_bytes\":%llu}",
               c?",":"",depth,2*depth,links,moves,moved,copied);
        assert(efs_query_disk_path(&d,depth+1,1,storage+1,2*depth-1)==EFS_ERR_NAMETOOLONG);
    }
    puts("]"); return 0;
}
'''


def inbox_probe():
    # Reuse the existing source-extraction fixture's type/stub setup. Execute
    # only its imports/assignments, never its compilation or test-run block.
    test = ROOT / 'tests/test_raft_pending_reads.py'
    tree = ast.parse(test.read_text())
    prefix = []
    for statement in tree.body:
        if isinstance(statement, ast.With):
            break
        if not isinstance(statement, (ast.Import, ast.ImportFrom, ast.Assign, ast.Expr)):
            raise RuntimeError('fixture setup changed; review before extracting')
        prefix.append(statement)
    namespace = {'__file__': str(test)}
    sys.path.insert(0, str(ROOT / 'tests'))
    try:
        exec(compile(ast.Module(body=prefix, type_ignores=[]), str(test), 'exec'), namespace)
    finally:
        sys.path.pop(0)
    code = namespace['code'].split('int main(void){', 1)[0]
    source = (ROOT / 'src/server/raft_host.c').read_text()
    limit = next(line.split()[-1] for line in source.splitlines() if line.startswith('#define HOST_INBOX_MAX '))
    assert limit == '256' and code.count('#define HOST_INBOX_MAX 16') == 1
    code = code.replace('#define HOST_INBOX_MAX 16', '#define HOST_INBOX_MAX ' + limit)
    needle = 'if(frames[i].consume && item.buf==frames[i].identity &&'
    assert code.count(needle) == 1
    code = code.replace(needle, 'if((retire_checks++,frames[i].consume) && item.buf==frames[i].identity &&')
    return '#include <stdio.h>\nstatic unsigned long long retire_checks;\n' + code + r'''
#undef free
static void trial(unsigned total,unsigned controls,int handled,int comma) {
    struct efs_raft_host h={0}; current=&h; h.g[1].group=2;
    assert(!pthread_mutex_init(&h.inbox_mu,NULL));
    calls=decoded=published=woken=0; discarded=0;retire_checks=0;forced_result=handled;
    efs_batch_obs_on=0;append_race=0;
    for(unsigned i=0;i<total;i++) {
        uint8_t *p=calloc(1,EFS_WIRE_RAFT_HDR_LEN);assert(p);
        p[0]=i<controls?EFS_RAFT_MSG_AE_REQ:EFS_RAFT_MSG_VOTE_REQ;
        p[2]=1;p[35]=1;
        h.inbox[h.inbox_n++]=(struct host_inbox_item){p,EFS_WIRE_RAFT_HDR_LEN,0,0};
        h.inbox_bytes+=EFS_WIRE_RAFT_HDR_LEN;
    }
    host_pending_reads(&h);
    unsigned consumed=handled==1?controls:0;
    unsigned long long expected=consumed?controls*(controls+1ULL)/2+(total-controls)*(unsigned long long)controls:0;
    assert((unsigned)calls==controls && discarded==consumed && retire_checks==expected);
    assert((unsigned)h.inbox_n==total-consumed && h.inbox_bytes==(total-consumed)*EFS_WIRE_RAFT_HDR_LEN);
    printf("%s{\"inbox_entries\":%u,\"captured_controls\":%u,\"handled_result\":%d,\"retirement_tests\":%llu,\"consumed\":%u,\"retained\":%d}",
           comma?",":"",total,controls,handled,retire_checks,discarded,h.inbox_n);
    for(int i=0;i<h.inbox_n;i++)free(h.inbox[i].buf);
    pthread_mutex_destroy(&h.inbox_mu);
}
int main(void) {
    printf("[");trial(16,16,1,0);trial(64,64,1,1);trial(HOST_INBOX_MAX,HOST_INBOX_MAX,1,1);
    trial(HOST_INBOX_MAX,HOST_INBOX_MAX/2,1,1);trial(HOST_INBOX_MAX,HOST_INBOX_MAX,2,1);
    puts("]");return 0;
}
'''


def codecs_probe():
    helpers = []
    for i, name in enumerate(('sim_dir', 'sim_raft')):
        text = (ROOT / ('src/sim/' + name + '.c')).read_text()
        for fn, signature in [('wr64', 'static void wr64('), ('rd64', 'static uint64_t rd64(')]:
            helpers.append(function(text, signature).replace(fn + '(', fn + '_' + str(i) + '('))
    return r'''
#include "efs/byteorder.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
''' + '\n'.join(helpers) + r'''
int main(void) {
    uint64_t values[]={0,1,UINT64_MAX,UINT64_C(0x8000000000000000),UINT64_C(0x0102030405060708)};
    unsigned cases=0;
    for(unsigned offset=0;offset<8;offset++)for(unsigned i=0;i<sizeof(values)/sizeof(values[0]);i++) {
        uint8_t a[24],b[24],expected[24];memset(a,0xa5,sizeof(a));memset(b,0xa5,sizeof(b));memset(expected,0xa5,sizeof(expected));
        wr64_0(a+offset,values[i]);wr64_1(b+offset,values[i]);efs_store_be64(expected+offset,values[i]);
        assert(!memcmp(a,expected,sizeof(a))&&!memcmp(b,expected,sizeof(b)));
        assert(rd64_0(a+offset)==values[i]&&rd64_1(b+offset)==values[i]&&efs_load_be64(expected+offset)==values[i]);cases++;
    }
    printf("{\"unaligned_width64_cases\":%u,\"existing_shared_helper_equivalent\":true}\n",cases);return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    source_files = ['src/meta/query_disk.c', 'src/server/raft_host.c', 'src/sim/sim_dir.c',
                    'src/sim/sim_raft.c', 'include/efs/byteorder.h', 'tests/test_raft_pending_reads.py']
    report = {'source': subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
              'platform': platform.platform(), 'python': platform.python_version(),
              'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in source_files},
              'limitation': 'Instrumented source-extracted operation counts and synthetic stubs, not live latency/throughput or full product qualification.'}
    for name, make in [('path-copy', path_probe), ('inbox-retirement', inbox_probe), ('sim-codecs', codecs_probe)]:
        report[name] = run(name, make(), output)
        (output / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
