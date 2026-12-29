#!/usr/bin/env python3
"""K631: a chunk image that holds bytes assumed from "no row" never takes a base from memory.

Runs the production code cut from src/client/write.c (the K88 base hint: cbase_note/apply/reconcile/hint; the merge
base fetch of a flush; the STALE repull; the replay; the put-id table and the record builder) against the production
publication apply (k631_apply_side.c). The fixtures and the replay's stubs are test_k38_stale_span_replay.py's.
Planted by this harness, and printed per arm: what each pull and each fetch of the chunk answers (right: the committed
row and bytes 'P'; older: an earlier generation, bytes 'o'; no row), one refusal of a correct first record where an
arm needs it, when this mount's commit of the chunk is noted, and the flush's lines around the fetch (own bytes over
the base, base = observed generation or 0, PUT with the observation). The flush does not run span_of(): the first
record is a full image except in the span arm.

The mount holds chunk bytes it committed ('P') and writes 'A' over [400, 700). After each arm the committed object's
bytes are compared one by one: 'P' outside that range, 'A' inside it once a replayed record is stored. Red (exit 1):
any other byte. The K88 arm (the image is all this writer's bytes, the commit is noted after the flush's "no row")
and the span arm must be accepted at once.

usage: test_k631_replay_zeros.py  (needs libefs.a)"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
k38 = root / 'tests' / 'test_k38_stale_span_replay.py'
ns = {'__file__': str(k38)}
sys.path.insert(0, str(root / 'tests'))
import sanitize_env
text = k38.read_text()
exec(compile(text[:text.index('with tempfile.TemporaryDirectory')], str(k38), 'exec'), ns)
src, fn, code = ns['src'], ns['fn'], ns['code']
code = code[:code.index('static void reset(void)\n{')]


def sub(a, b):
    global code
    assert code.count(a) == 1, a
    code = code.replace(a, b)


hint = src[src.index('#define CBASE_SLOTS'):src.index('return gen;\n}', src.index('static uint64_t cbase_hint(')) + 14]
sub('static void cbase_note(const struct efs_chunk_rec *r){(void)r;}\n'
    'static void cbase_reconcile(const struct efs_chunk_rec *r,uint64_t g){(void)r;(void)g;}\n',
    'static void cbase_note(const struct efs_chunk_rec *r);\n'
    'static void cbase_reconcile(const struct efs_chunk_rec *r,uint64_t g);\n'
    'static uint64_t cbase_hint(efs_ino_t ino,uint32_t ci,uint64_t drop);\n')
a = code.index('int efs_client_fetch_published_chunk_obs(')
b = code.index('int efs_client_overlay_span(')
code = code[:a] + r'''
enum { RIGHT, OLDER, NOROW };
static int ans_pull, ans_fetch;
static uint64_t confirmed, older = 0xc28987f070b5f01aull;
int efs_client_fetch_published_chunk_obs(efs_ino_t ino,uint32_t ci,uint8_t *buf,uint32_t len,
                                         struct efs_chunk_entry *obs,int *have_obs)
{(void)ino;(void)ci;memset(obs,0,sizeof(*obs));*have_obs=ans_fetch!=NOROW;
 if(ans_fetch==NOROW){memset(buf,0,len);return EFS_OK;}
 obs->generation=ans_fetch==RIGHT?confirmed:older;memset(buf,ans_fetch==RIGHT?'P':'o',len);return EFS_OK;}
''' + code[b:]
sub('{(void)ino;(void)lo;(void)hi;bits[0]=0;return EFS_OK;}',
    '{(void)ino;(void)lo;(void)hi;bits[0]=ans_pull==NOROW;'
    'if(ans_pull!=NOROW){row.generation=ans_pull==RIGHT?confirmed:older;}return EFS_OK;}')
sub('static int dcache_trace_on(void){return 0;}',
    'static int dcache_trace_on(void){return 0;}\n__attribute__((unused)) static void wb_note_unused(void){}')

# the two flush calls, as they stand in write.c: run here as text, their place in the flush is not run
calls = re.findall(r'efs_chunk_own_run\(&(\w+), own && [^;]*;', src)
assert calls[:2] == ['obs', 'merge_obs'], calls  # the detached flush, the slot flush; the replay's is run as code
stmts = [m.group(0) for m in re.finditer(r'efs_chunk_own_run\(&\w+, own && [^;]*;', src)]
flush = ''.join('static void %s(struct efs_chunk_entry *p,const uint64_t *own){struct efs_chunk_entry %s=*p;'
                'uint32_t len=LEN,a0=0,n0=0;%s *p=%s;}\n' % (f, v, st, v)
                for f, v, st in zip(('flush_detached', 'flush_slot'), calls, stmts))
code += hint + '\n' + fn('dcache_fetch_merge_base') + '\n' + flush + r'''
void k_truncate(int seen);
uint64_t k_object_of(uint64_t tag);
uint64_t k_setup(void);
uint64_t k_committed(void);
int k_apply(uint64_t base_gen,uint32_t n,uint64_t seq,uint32_t delta_off,uint32_t delta_len,uint64_t tag);
static uint64_t tag=0x200;
static const char *name[]={"right","older","no row"};
/* A REPORT's record of the slot's object, as report_dirty_ino_run builds it (cbase_apply follows the fill). */
static void record(struct efs_chunk_rec *r,uint64_t *seq)
{
 memset(r,0,sizeof(*r));r->ino=INO;r->chunk_index=CI;r->base_gen=slot.base_gen;*seq=0;
 assert(report_fill_owned(INO,CI,r,seq,nodes));cbase_apply(r);
}
static uint8_t stored_img[LEN];
static int behind;
static int noted_after,whole_own; /* noted only after the flush's look; own bytes cover the chunk */ /* behind: STALE rounds answered "no row" before the member answers right */
/* the bytes of the object the metadata names now: the confirmed one, or the record's whose apply was accepted */
static int bytes_wrong(int accepted,int *own)
{
 int outside=0;*own=0;
 if(whole_own&&accepted){for(int i=0;i<LEN;i++){*own+=put_img[i]!='A';}return 0;}
 if(accepted){memcpy(stored_img,put_img,LEN);}else{memset(stored_img,'P',LEN);}
 for(int i=0;i<LEN;i++){
  if(i>=400&&i<700){*own+=stored_img[i]!=(accepted?'A':'P');}else{outside+=stored_img[i]!='P';}
 }
 return outside;
}
static void span_arm(void);
static int arm(const char *what,int pulled,int flush,int repull,int fetch,int plant_refusal)
{
 for(uint64_t i=0;g_putid&&i<=g_putid_mask;i++)g_putid[i].ino=0;
 g_putid_live=g_putid_used=0;memset(&slot,0,sizeof(slot));memset(&row,0,sizeof(row));memset(g_cbase,0,sizeof(g_cbase));
 memcpy(row.fragment_nodes,nodes,sizeof(nodes));
 confirmed=k_setup();row.generation=confirmed;
 struct efs_chunk_rec mine={.ino=INO,.chunk_index=CI,.chunk_generation=confirmed,.file_generation=1};
 if(!noted_after){cbase_note(&mine);} /* this mount committed the confirmed image */
 uint32_t at=whole_own?0:400,n=whole_own?LEN:300;
 slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);memset(slot.data+at,'A',n);
 own_set(&slot,at,n);slot.wend=at+n;slot.dirty=1;
 /* first flush */
 uint8_t base[LEN];struct efs_chunk_entry obs;int have=0;
 ans_pull=pulled;ans_fetch=flush;
 memset(&obs,0,sizeof(obs));
 assert(dcache_fetch_merge_base(INO,CI,whole_own?NULL:base,LEN,&obs,&have)==EFS_OK);
 memcpy(base+at,slot.data+at,n);
 flush_detached(&obs,slot.own);
 uint64_t bg=have?obs.generation:0,s1=dcache_seq_next(&slot);
 assert(dcache_put_now(INO,CI,base,LEN,bg,s1,LEN,0,0,&obs)==EFS_OK); /* as the flush: an empty observation when no row */
 slot.base_gen=bg;slot.have_base=have;
 if(noted_after){cbase_note(&mine);} /* the earlier image's REPORT answer arrives now */
 struct efs_chunk_rec sent,rec;uint64_t sent_seq,seq;
 record(&sent,&sent_seq);
 int rc=plant_refusal?EFS_ERR_STALE:k_apply(sent.base_gen,sent.delta_base_n,sent.delta_base_seq,sent.delta_off,sent.delta_len,++tag);
 printf("%s\n  planted: flush pull %s, flush fetch %s, refusal %s\n",what,name[pulled],name[flush],
        plant_refusal?"planted":"none");
 if(noted_after){printf("  planted: the commit is noted after the flush's look; own bytes %s\n",whole_own?"cover the chunk":"[400,700)");}
 if(rc==EFS_OK){ /* accepted at once: no STALE round */
  assert(k_committed()!=confirmed&&sent.chunk_generation==next_object);
  int own,outside=bytes_wrong(1,&own);
  printf("  first record: base %s, STORED; stored object: %d of %d bytes outside own wrong, %d of 300 own wrong%s\n",
         sent.base_gen==confirmed?"confirmed":sent.base_gen?"other":"0",outside,LEN-300,own,
         outside||own?"  <- RED":"");
  free(slot.data);return outside||own;
 }
 assert(rc==EFS_ERR_STALE);
 /* the STALE round: repull, replay, rebuilt record */
 int rounds=0;
 again:
 rounds++;ans_pull=rounds<=behind?NOROW:repull;ans_fetch=rounds<=behind?NOROW:fetch;nput=0;
 efs_ino_t inos[1]={INO};uint32_t cis[1]={CI};struct dirty_snap ds={1,inos,cis};
 assert(stale_repull_replay(&ds,INO,&sent,&sent_seq,1)==EFS_OK&&nput==1);
 record(&rec,&seq);
 rc=k_apply(rec.base_gen,rec.delta_base_n,rec.delta_base_seq,rec.delta_off,rec.delta_len,++tag);
 if(rc==EFS_ERR_STALE&&behind&&rounds<=behind){sent=rec;sent_seq=seq;goto again;}
 assert((rc==EFS_OK)==(k_committed()!=confirmed)&&rec.chunk_generation==next_object);
 int own,outside=bytes_wrong(rc==EFS_OK,&own),lost=outside||own;
 if(behind){printf("  planted: repull and replay fetch no row for %d rounds, then repull %s, fetch %s; rounds run %d\n",
                   behind,name[repull],name[fetch],rounds);}
 else{printf("  planted: repull %s, replay fetch %s\n",name[repull],repull==NOROW?"not asked":name[fetch]);}
 printf("  replayed record: base %s, %s; stored object: %d of %d bytes outside own wrong, %d of 300 own wrong%s\n",
        rec.base_gen==confirmed?"confirmed":rec.base_gen==older?"older":rec.base_gen?"other":"0",
        rc==EFS_OK?"STORED":rc==EFS_ERR_STALE?"STALE":"error",outside,LEN-300,own,lost?"  <- RED":"");
 free(slot.data);
 return lost;
}
/* a span record with base 0, sent after a wrong "no row": it stores its own range over the committed base only */
static void span_arm(void)
{
 for(uint64_t i=0;g_putid&&i<=g_putid_mask;i++)g_putid[i].ino=0;
 g_putid_live=g_putid_used=0;memset(&slot,0,sizeof(slot));memset(g_cbase,0,sizeof(g_cbase));
 confirmed=k_setup();row.generation=confirmed;
 struct efs_chunk_rec mine={.ino=INO,.chunk_index=CI,.chunk_generation=confirmed,.file_generation=1},rec;
 cbase_note(&mine);
 uint8_t img[LEN];memset(img,0,LEN);memset(img+400,'A',300);
 struct efs_chunk_entry obs;memset(&obs,0,sizeof(obs));
 slot.ino=INO;slot.ci=CI;slot.base_gen=0;
 assert(dcache_put_now(INO,CI,img,LEN,0,dcache_seq_next(&slot),700,400,300,&obs)==EFS_OK);
 uint64_t seq;record(&rec,&seq);
 assert(rec.delta_off==400&&rec.delta_len==300&&rec.base_gen==0);
 int rc=k_apply(rec.base_gen,rec.delta_base_n,rec.delta_base_seq,rec.delta_off,rec.delta_len,++tag);
 printf("span record with base 0: apply rc %d, committed object %s\n",rc,k_committed()==confirmed?"unchanged":"moved");
 assert(rc==EFS_OK&&k_committed()==confirmed);
 puts("span, base 0\n  accepted: range [400,700) added over the committed object, which stays");
}
/* An image with the program's own [off,off+n) over what `row_is` says was fetched (empty: a "no row"), as a flush
 * PUTs it; `base` is what the PUT names before the hint. */
static void image(uint32_t off,uint32_t n,uint64_t base,struct efs_chunk_entry row_is)
{
 uint8_t img[LEN];memset(img,0,LEN);memset(img+off,'A',n);
 memset(&slot,0,sizeof(slot));slot.ino=INO;slot.ci=CI;slot.len=LEN;own_set(&slot,off,n);
 struct efs_chunk_entry obs=row_is;
 flush_slot(&obs,slot.own);
 slot.base_gen=base;
 assert(dcache_put_now(INO,CI,img,LEN,base,dcache_seq_next(&slot),off+n,0,0,&obs)==EFS_OK);
}
static void own_put(uint32_t n,uint64_t base){image(0,n,base,(struct efs_chunk_entry){0});}
static void fresh(struct efs_chunk_rec *mine)
{
 for(uint64_t i=0;g_putid&&i<=g_putid_mask;i++)g_putid[i].ino=0;
 g_putid_live=g_putid_used=0;memset(g_cbase,0,sizeof(g_cbase));
 confirmed=k_setup();row.generation=confirmed;
 *mine=(struct efs_chunk_rec){.ino=INO,.chunk_index=CI,.chunk_generation=confirmed,.file_generation=1};
}
/* sends the slot's record; 1 accepted (the committed object moved), 0 STALE (it stays) */
static int sent_stored(const char *what,int want,struct efs_chunk_rec *out)
{
 struct efs_chunk_rec rec;uint64_t seq,before=k_committed();
 record(&rec,&seq);
 int rc=k_apply(rec.base_gen,0,0,0,0,++tag);
 assert(rc==EFS_OK||rc==EFS_ERR_STALE);
 assert((rc==EFS_OK)==(k_committed()!=before));
 printf("%s\n  %s%s\n",what,rc==EFS_OK?"STORED":"STALE, the committed object stays",(rc==EFS_OK)==want?"":"  <- RED");
 if(out){*out=rec;out->chunk_generation=rec.chunk_generation;}
 return (rc==EFS_OK)!=want;
}
/* an image committed by this mount, over what `row_is` says, and noted */
static void noted(uint32_t n,struct efs_chunk_entry row_is)
{
 struct efs_chunk_rec first;uint64_t seq;
 next_object=k_object_of(tag+1)-1;image(0,n,confirmed,row_is);record(&first,&seq);
 assert(k_apply(first.base_gen,0,0,0,0,++tag)==EFS_OK&&k_committed()==first.chunk_generation);
 cbase_note(&first);
}
/* a STALE first record, then the replay on "no row": the replayed image takes the hint and is stored */
static int replay_arm(const char *what,int whole)
{
 struct efs_chunk_rec mine,sent,rec;uint64_t sent_seq,seq;
 fresh(&mine);
 if(whole){cbase_note(&mine);}else{noted(300,(struct efs_chunk_entry){0});}
 uint32_t at=whole?400:0,n=whole?300:700;
 memset(&slot,0,sizeof(slot));slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);
 memset(slot.data,'A',whole?LEN:700);own_set(&slot,at,n);slot.wend=at+n;slot.dirty=1;
 if(whole){OWN_WHOLE();}
 struct efs_chunk_entry empty={0};
 assert(dcache_put_now(INO,CI,slot.data,LEN,0,dcache_seq_next(&slot),LEN,0,0,&empty)==EFS_OK);
 record(&sent,&sent_seq);assert(sent.base_gen==0);
 ans_pull=ans_fetch=NOROW;nput=0;
 efs_ino_t inos[1]={INO};uint32_t cis[1]={CI};struct dirty_snap ds={1,inos,cis};
 assert(stale_repull_replay(&ds,INO,&sent,&sent_seq,1)==EFS_OK&&nput==1);
 record(&rec,&seq);
 int rc=k_apply(rec.base_gen,0,0,0,0,++tag);
 printf("%s\n  %s%s\n",what,rc==EFS_OK?"STORED":"STALE, the committed object stays",rc==EFS_OK?"":"  <- RED");
 free(slot.data);
 return rc!=EFS_OK;
}
/* which images may take the remembered base: own bytes from 0 reaching as far as the noted image */
static int own_arms(void)
{
 struct efs_chunk_rec mine,first;uint64_t seq;int red=0;
 /* K88, short: the second image is PUT while the first one's REPORT is still out, so the entry is replaced */
 fresh(&mine);
 next_object=k_object_of(tag+1)-1;own_put(300,confirmed);record(&first,&seq);
 assert(k_apply(first.base_gen,0,0,0,0,++tag)==EFS_OK&&k_committed()==first.chunk_generation);
 own_put(700,0);
 cbase_note(&first);
 red+=sent_stored("k88 short: own [0,700) after own [0,300) was committed",1,NULL);
 fresh(&mine);
 next_object=k_object_of(tag+1)-1;own_put(300,confirmed);record(&first,&seq);
 assert(k_apply(first.base_gen,0,0,0,0,++tag)==EFS_OK&&k_committed()==first.chunk_generation);
 cbase_note(&first);
 own_put(200,0);
 red+=sent_stored("shorter than noted: own [0,200) after own [0,300)",0,NULL);
 /* a noted image that carries bytes past its own run: its reach is the chunk, so an own [0,460) does not take it */
 const struct { const char *what; struct efs_chunk_entry row_is; } holds[]={
  {"noted image built on a span-only row, then own [0,460)",{.ndelta=1}},
  {"noted image built on a row with a generation, then own [0,460)",{.generation=7}},
  {"noted image built on a packed row, then own [0,460)",{.packed={.segment_id=1}}}};
 for(int i=0;i<3;i++){
  fresh(&mine);noted(450,holds[i].row_is);own_put(460,0);
  red+=sent_stored(holds[i].what,0,NULL);
 }
 fresh(&mine);noted(300,(struct efs_chunk_entry){0});image(100,600,0,(struct efs_chunk_entry){0});
 red+=sent_stored("own run not from 0: [100,700) after own [0,300)",0,NULL);
 red+=replay_arm("replay: own [0,700) on no row after own [0,300)",0);
 red+=replay_arm("replay: a whole write()'s image on no row",1);
 fresh(&mine);cbase_note(&mine);
 own_put(700,0);
 red+=sent_stored("short over longer: own [0,700), noted image of unknown length",0,NULL);
 /* another mount rewrites the chunk after the noted commit */
 fresh(&mine);cbase_note(&mine);
 assert(k_apply(confirmed,0,0,0,0,++tag)==EFS_OK);
 own_put(LEN,0);
 red+=sent_stored("peer rewrite after the noted commit: whole own image",0,NULL);
 /* truncate() shrinks (and the file grows again) between the noted commit and the next own image */
 fresh(&mine);cbase_note(&mine);k_truncate(0);
 own_put(LEN,0);
 red+=sent_stored("truncate() not yet seen by the writer: whole own image",0,NULL);
 fresh(&mine);cbase_note(&mine);k_truncate(1);
 own_put(300,0);
 red+=sent_stored("truncate() seen by the writer: own [0,300)",0,NULL);
 return red;
}
int main(void)
{
 setvbuf(stdout,NULL,_IOLBF,0);
 int lost=0;
 assert(!arm("control",OLDER,OLDER,RIGHT,RIGHT,0));
 lost+=arm("f",RIGHT,NOROW,NOROW,NOROW,0); /* two replies inside one flush: no refusal needed */
 lost+=arm("c",OLDER,OLDER,RIGHT,NOROW,0);
 lost+=arm("d",RIGHT,RIGHT,RIGHT,NOROW,1);
 lost+=arm("e",OLDER,OLDER,NOROW,NOROW,0);
 noted_after=1;
 lost+=arm("g, commit noted after the flush's no row",RIGHT,NOROW,NOROW,NOROW,0);
 whole_own=1;
 { int k88=arm("k88, all own bytes, commit noted after the flush's no row",NOROW,NOROW,RIGHT,RIGHT,0);
   assert(!k88&&k_committed()!=confirmed); } /* taken at once: a refusal would have run a replay */
 whole_own=noted_after=0;
 span_arm();
 lost+=own_arms();
 lost+=arm("forgotten",RIGHT,RIGHT,NOROW,NOROW,1); /* cbase_reconcile drops the hint the refused record was sent on */
 lost+=arm("all no row",NOROW,NOROW,NOROW,NOROW,0); /* the flush's own absent branch drops the hint */
 behind=3;lost+=arm("behind for 3 rounds",OLDER,OLDER,RIGHT,RIGHT,0);behind=0;
 puts(lost?"K631 RED: a stored object holds wrong bytes":"K631 PASS");
 return lost!=0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k631-replay-') as d:
    p = Path(d) / 'h.c'
    p.write_text('#define BODY_LABEL(e,g) %s\n' % ns['LABEL'] + code)
    cc = shlex.split(os.getenv('CC', 'cc')) + ['-g', '-O1', '-pthread', '-D_GNU_SOURCE', '-I' + str(root / 'include'),
                                             '-I' + str(root / 'src/common'), '-I' + str(root / 'src/client'),
                                             '-I' + str(root / 'deps/blake3'), '-I' + str(root / 'tests'),
                                             '-I' + str(root)]
    subprocess.run(cc + ['-std=gnu11', '-c', str(p), '-o', d + '/h.o'], check=True)
    subprocess.run(cc + ['-std=gnu11', '-c', str(root / 'tests/k631_apply_side.c'), '-o', d + '/a.o'], check=True)
    subprocess.run(cc + [d + '/h.o', d + '/a.o', sanitize_env.libefs(), '-lpthread', '-lm', '-ldl', '-libverbs',
                         '-o', d + '/t'], check=True)
    sys.stdout.flush()
    sys.exit(subprocess.run([d + '/t']).returncode)
