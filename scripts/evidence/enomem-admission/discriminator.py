#!/usr/bin/env python3
"""Diagnostic-only copy generator. No operation-path logging; no deployment.
Usage: discriminator.py SOURCE_ROOT FRESH_OUTPUT_DIRECTORY
Collector must call enomem_dump after joining workers. Source-bound full-client
capture evidence lives under results/soak. An output directory is not an execution grant.
"""
from pathlib import Path
import hashlib,json,re,sys

def instrument(write,append):
    start=write.index('static int fuse_write_admit_run(size_t size, struct efs_buf_pressure_waiter *waiter)')
    end=write.index('\npressure_exhausted:',start)
    body=write[start:end]
    pattern=r'efs_buf_reserve_request\(bytes,\s*chunks \* EFS_DCACHE_ENTRY_BUDGET\)'
    matches=list(re.finditer(pattern,body))
    if len(matches)!=5:raise ValueError('reservation sites changed')
    for i,m in reversed(list(enumerate(matches,1))):
        body=body[:m.start()]+f'diagnostic_reserve(bytes, chunks * EFS_DCACHE_ENTRY_BUDGET, {i})'+body[m.end():]
    helper='''#define EFS_ENOMEM_DIAGNOSTIC_IMPLEMENTATION
#include "terminal.h"
static int diagnostic_reserve(uint64_t bytes,uint64_t metadata,unsigned site)
{
    int rc=efs_buf_reserve_request(bytes,metadata);
    if (rc==EFS_ERR_NOMEM && enomem_current) {
        enomem_current->stage=1; enomem_current->site=site;
        enomem_current->cause=rc;
    }
    return rc;
}

'''
    write=write[:start]+helper+body+write[end:]
    old='static int fuse_write_admit(size_t size)'
    if write.count(old)!=1:raise ValueError('admission owner changed')
    write=write.replace(old,'static int diagnostic_admit_inner(size_t size)',1)
    at=write.index('\nstatic int efs_fuse_write_store(')
    wrapper='''
static int fuse_write_admit(size_t size)
{
    struct enomem_context context;
    enomem_begin(&context,size);
    int rc=diagnostic_admit_inner(size);
    return enomem_end(&context,rc);
}
'''
    write=write[:at]+wrapper+write[at:]
    old='''    int rc = efs_dcache_flush_pressure_ino(ino);
    /* K170: a cohort cut short by the scratch budget still PUT its leading chunks (their
     * copies are already freed); REPORT commits them and releases their body pins, which
     * lets the writer's trim free the bodies, the memory this writer can reclaim. */
    if (rc == EFS_OK || rc == EFS_ERR_NOMEM || rc == EFS_ERR_DRAIN_BUDGET) {
        int rr = efs_client_report_pressure_ino(ino);
        /* The cohort keeps its own origin when its REPORT is merely BUSY or cut by the budget. */
        if (rr != EFS_OK && (rc == EFS_OK || (rr != EFS_ERR_BUSY && rr != EFS_ERR_DRAIN_BUDGET))) rc = rr;
    }
    return rc;'''
    if append.count(old)!=1:raise ValueError('pressure owner changed')
    append=append.replace('#include "writeback.h"', '#include "writeback.h"\n#include "terminal.h"',1).replace(old,'''    int rc = efs_dcache_flush_pressure_ino(ino);
    if (rc != EFS_OK && rc != EFS_ERR_NOMEM && rc != EFS_ERR_DRAIN_BUDGET) { enomem_pressure(2,ino,rc); return rc; }
    int flush_rc = rc, rr = efs_client_report_pressure_ino(ino);
    if (rr != EFS_OK && (flush_rc == EFS_OK || (rr != EFS_ERR_BUSY && rr != EFS_ERR_DRAIN_BUDGET))) { enomem_pressure(3,ino,rr); return rr; }
    if (flush_rc != EFS_OK) enomem_pressure(2,ino,flush_rc);
    return flush_rc;''',1)
    return write,append

def classify(text):
    """Reject absent/truncated/duplicate captures rather than infer no failure."""
    try:
        rows=[json.loads(line) for line in text.splitlines()]
        s=rows[-1]
        if set(s)!={'type','schema','joined','requests','finished','total','retained','dropped','other_errors'}:raise ValueError()
        if any(type(s[k]) is not int or s[k]<0 for k in set(s)-{'type'}):raise ValueError()
        if s['type']!='summary' or s['schema']!=1 or s['joined']!=1:raise ValueError()
        events=rows[:-1]
        if s['total']+s['other_errors']>s['finished']:raise ValueError()
        if s['requests']!=s['finished'] or s['dropped'] or s['total']!=len(events) or s['retained']!=len(events):raise ValueError()
        if len(events)>1024 or len({r['request'] for r in events})!=len(events):raise ValueError()
        for r in events:
            if set(r)!={'type','request','size','ino','stage','site','cause','rc'}:raise ValueError()
            if any(type(r[k]) is not int for k in set(r)-{'type'}):raise ValueError()
            if r['type']!='enomem' or r['rc']!=-12 or r['cause']!=-2 or r['stage'] not in (1,2,3) or not 0<r['request']<=s['requests']:raise ValueError()
            if not 0<r['size']<=4294967295 or r['ino']<0:raise ValueError()
            if r['stage']==1 and (not 1<=r['site']<=5 or r['ino']):raise ValueError()
            if r['stage']!=1 and (r['site'] or not r['ino']):raise ValueError()
        return {'complete':True,'events':events,'natural_reproduction':False}
    except (ValueError,KeyError,IndexError,TypeError):
        return {'complete':False,'events':[],'natural_reproduction':False}


def instrument_main(main):
    """No product files changed. Only diagnostic copies get startup/exit hooks."""
    start='int main(int argc, char **argv)\n{'
    finish='    int ret = efs_fuse_main_mt(fuse_argc, fuse_argv);'
    if main.count(start)!=1 or main.count(finish)!=1:
        raise ValueError('client lifecycle changed')
    main=main.replace(start,'#include "capture.h"\n'+start+
        '\n    if (enomem_capture_start()) return 125;',1)
    return main.replace(finish,finish+
        '\n    if (enomem_capture_finish()) ret = 125;',1)


def classify_bound(text, expected):
    """Expected identity comes from the supervisor, never the capture itself."""
    bad={'complete':False,'events':[],'natural_reproduction':False}
    if not isinstance(text,str) or len(text.encode())>512*1024:return bad
    try:
        first,body=text.split('\n',1)
        def pairs(items):
            row={}
            for k,v in items:
                if k in row:raise ValueError('duplicate key')
                row[k]=v
            return row
        producer=json.loads(first,object_pairs_hook=pairs)
        if set(producer)!={'type','schema','nonce','producer_instance','build_digest','source_digest','process_start_digest','pid'}:return bad
        if producer['type']!='producer' or type(producer['schema']) is not int or producer['schema']!=1:return bad
        for field,size in [('nonce',32),('producer_instance',32),('build_digest',64),('source_digest',64),('process_start_digest',64)]:
            if not isinstance(producer[field],str) or not re.fullmatch('[0-9a-f]{%d}'%size,producer[field]):return bad
        if type(producer['pid']) is not int or producer['pid']<=0:return bad
        if {k:producer[k] for k in ('nonce','producer_instance','build_digest','source_digest','process_start_digest','pid')}!=expected:return bad
        # Strict duplicate-key check applies to every event as well.
        for line in body.splitlines():json.loads(line,object_pairs_hook=pairs)
        result=classify(body)
        if result['complete']:result['producer']=expected.copy()
        return result
    except (ValueError,TypeError,KeyError):return bad

if __name__=='__main__':
    source,out=map(Path,sys.argv[1:]);base=source/'src/client/efs_fuse'
    inputs={n:(base/n).read_bytes() for n in ('write.c','append.c','main.c')}
    w,a=instrument(inputs['write.c'].decode(),inputs['append.c'].decode())
    out.mkdir(exist_ok=False)
    for name,data in {'write.c':w,'append.c':a,'main.c':instrument_main(inputs['main.c'].decode()),**{n:Path(__file__).with_name(n).read_text() for n in ('terminal.h','capture.h')}}.items():
        (out/name).write_text(data)
    print(json.dumps({'inputs':{n:hashlib.sha256(v).hexdigest() for n,v in inputs.items()},'outputs':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()},'scope':'diagnostic generation only; this command does not execute the collector'},sort_keys=True))
