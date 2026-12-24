#!/usr/bin/env python3
"""K497 follow-up: an object superseded while its REPORT was unanswered, then that REPORT answered STALE.

A pwrite()s X, uploads it (object 1, a span) and sends the REPORT; a copy is applied, the answer is lost. With step
2, A pwrite()s Y elsewhere in the chunk and uploads it (object 2), which marks object 1's ticket done. B writes over
X and publishes. A second copy of the REPORT answers STALE. What A's replay then stores at X is asserted: B's bytes
('P', the fetched row), never A's X again. Without step 2 (control) this is K225.

The write.c functions of tests/test_k38_stale_span_replay.py, plus the real efs_client_put_done,
efs_client_put_published and own_ticket_state of put_ticket_owner.c over a small ledger.

answered(): the same loss with no fault at all. Object 1's REPORT answers OK while Y waits or is uploaded, so the
entry keeps X in its own ranges (dcache_note_committed drops them only when no newer snapshot or write waits). The
STALE of the next record is forced and Y's upload is hand-driven as a span; the real flush of two ranges folds them
all onto the fetched row (by source).

1.0.1: "Y dirty" after an OK answer is fixed (its red-before). "refused in part, Y uploaded", "no lost answer, Y
uploaded" and "superseded" still store A's X: asserted as today's outcome, row K527."""
from pathlib import Path
import os, re, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
root = Path(__file__).resolve().parents[1]
k38 = (root / 'tests/test_k38_stale_span_replay.py').read_text()
ns = {'__file__': str(root / 'tests/test_k38_stale_span_replay.py')}
exec(k38[:k38.index('int main(void)')] + "'''", ns)
code = ns['code']
owner = Path(os.environ.get('K497_OWNER_SOURCE', root / 'src/client/put_ticket_owner.c')).read_text()


def ofn(name):
    m = re.search(r'^[^\n;]*\b' + name + r'\([^;]*?\)\n\{', owner, re.M)
    return owner[m.start():owner.index('\n}', m.end()) + 2] + '\n'


def cut(start, end):
    global code
    a = code.index(start)
    code = code[:a] + code[code.index(end, a) + len(end):]


cut('void efs_client_put_done(', 'settled++;}\n')
cut('/* the classifier\'s own read:', 'return pub_rc?pub_rc:o==pub_obj;}\n')
# K474: the own bytes are a byte map, not ranges (tests/dcache_own.py)
ledger = r'''
/* the ledger: what put_ticket_owner.c's three functions read */
struct ledger_entry {struct efs_put_ticket ticket;int putting,done;uint64_t same_next;};
static struct {pthread_mutex_t mu;struct ledger_entry e[16];unsigned n;uint64_t head;} g_ledger={.mu=PTHREAD_MUTEX_INITIALIZER};
static struct ledger_entry *ledger_linked(uint64_t seq)
{for(unsigned i=0;i<g_ledger.n;i++)if(g_ledger.e[i].ticket.id.seq==seq)return &g_ledger.e[i];return NULL;}
static struct ledger_entry *ledger_find(uint64_t seq){return ledger_linked(seq);}
static uint64_t *object_bucket(uint64_t object){(void)object;return &g_ledger.head;}
static int settle_wanted(void){return 0;}
void efs_client_put_settle_kick(void){}
static void ledger_note(efs_ino_t ino,uint32_t ci,const struct efs_put_ticket *t)
{struct ledger_entry *e=&g_ledger.e[g_ledger.n++];memset(e,0,sizeof(*e));e->ticket=*t;e->ticket.ino=ino;e->ticket.ci=ci;
 e->same_next=g_ledger.head;g_ledger.head=t->id.seq;}
int efs_client_rpc_put_ticket(const struct efs_put_ticket *t,int probe,uint32_t *state)
{(void)probe;*state=t->object==pub_obj?EFS_PUT_TICKET_PUBLISHED:EFS_PUT_TICKET_ADMITTED;return EFS_OK;}
''' + ofn('efs_client_put_done') + ofn('own_ticket_state') + ofn('efs_client_put_published')
mark = '/* The PUT lands: putid_note and the slot record'
assert mark in code
code = code.replace(mark, ledger + mark)
BYTEMAP = 'static uint32_t own_runs(' in code
ledger_listed = '#define LISTED(e) own_runs(e)\n' if BYTEMAP else '#define LISTED(e) ((unsigned)(e)->nrange)\n'
note = 'putid_note(ino,ci,object,seq,nodes,cks,doff,dlen,0,0,obs,bg,&t);'
assert note in code
code = code.replace(note, 'ledger_note(ino,ci,&t);' + note)

code += ledger_listed + r'''
static void patch_and_put(uint32_t at,char what)
{
 uint8_t b[4];memset(b,what,4);
 assert(dcache_patch(INO,CI,at,b,4)==0);
 uint64_t s=dcache_seq_next(&slot);slot.dirty=0;
 assert(dcache_put_now(INO,CI,slot.data,LEN,OLD_BASE,s,at+4,at,4,NULL)==EFS_OK);
}
/* 1: the replay stored A's X over B's bytes */
static int run(int superseded)
{
 struct efs_chunk_rec r1,r2;int red=0;
 reset();real_commit=1;g_ledger.n=0;g_ledger.head=0;
 slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);slot.have_base=1;slot.base_gen=OLD_BASE;
 patch_and_put(SPAN_OFF,'X');
 uint64_t first=slot.object_gen,seq1=send_report(&r1);
 assert(r1.delta_len&&r1.base_gen==OLD_BASE);
 pub_obj=first; /* a copy was applied; its answer is lost */
 if(superseded)patch_and_put(200,'Y');
 printf("%s: object 1 done=%d held=%d\n",superseded?"superseded":"control",ledger_find(r1.put_seq)->done,
        efs_client_put_held(INO,CI,first));
 /* B wrote over X: the row is on NEW_BASE and the fetch reads 'P' */
 assert(stale(&r1,seq1)==EFS_OK);
 printf("  STALE for object 1: stored=%u byte at X='%c' at Y='%c' own ranges=%u\n",nput,
        nput?put_img[SPAN_OFF]:'-',nput?put_img[200]:'-',LISTED(&slot));
 red|=nput&&put_img[SPAN_OFF]=='X';
 if(superseded&&!nput){ /* nothing stored yet: object 2's own REPORT goes next, on the old base, and is refused */
  uint64_t seq2=send_report(&r2);assert(r2.base_gen==OLD_BASE);
  assert(stale(&r2,seq2)==EFS_OK);
  printf("  STALE for object 2: stored=%u byte at X='%c' at Y='%c'\n",nput,
         nput?put_img[SPAN_OFF]:'-',nput?put_img[200]:'-');
  red|=nput&&put_img[SPAN_OFF]=='X';
 }
 free(slot.data);
 return red;
}
/* No fault: object 1's REPORT answers OK. y: 0 nothing else written, 1 Y written and not yet uploaded, 2 Y uploaded
 * (object 2) before the answer. B then writes over X and A's next record is refused. 1: A's X is stored again. */
static int answered(int y)
{
 struct efs_chunk_rec r1,r2;int red=0;uint8_t b[4]={'Y','Y','Y','Y'};
 reset();real_commit=1;g_ledger.n=0;g_ledger.head=0;
 slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);slot.have_base=1;slot.base_gen=OLD_BASE;
 patch_and_put(SPAN_OFF,'X');
 uint64_t seq1=send_report(&r1);
 if(y==1)assert(dcache_patch(INO,CI,200,b,4)==0);
 if(y==2)patch_and_put(200,'Y');
 (void)dcache_note_committed(INO,CI,r1.delta_len?r1.base_gen:r1.chunk_generation,r1.chunk_generation,seq1);
 printf("answered OK, y=%d: own ranges=%u",y,LISTED(&slot));
 if(y){
  if(y==1){uint64_t s=dcache_seq_next(&slot);slot.dirty=0;
   assert(dcache_put_now(INO,CI,slot.data,LEN,OLD_BASE,s,204,200,4,NULL)==EFS_OK);}
  uint64_t seq2=send_report(&r2);
  assert(stale(&r2,seq2)==EFS_OK); /* B wrote over X */
  red=nput&&put_img[SPAN_OFF]=='X';
  printf("; STALE for the next record: stored=%u byte at X='%c'",nput,nput?put_img[SPAN_OFF]:'-');
 }
 printf("\n");
 free(slot.data);
 return red;
}
/* REPORT refused in part: object 1's record applied, another record of the same REPORT lost. The answer is STALE, the
 * row shows object 1. No lost answer. y: 0 nothing else, 2 Y uploaded before that answer. */
static int partial(int y)
{
 struct efs_chunk_rec r1,r2;int red=0;
 reset();real_commit=1;g_ledger.n=0;g_ledger.head=0;
 slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);slot.have_base=1;slot.base_gen=OLD_BASE;
 patch_and_put(SPAN_OFF,'X');
 uint64_t seq1=send_report(&r1);
 if(y)patch_and_put(200,'Y');
 row.ndelta=1;row.deltas[0].off=r1.delta_off;row.deltas[0].len=r1.delta_len;row.deltas[0].generation=r1.chunk_generation;
 assert(stale(&r1,seq1)==EFS_OK&&!nput); /* found in the row: committed, nothing replayed */
 printf("refused in part, y=%d: own ranges=%u",y,LISTED(&slot));
 if(y){
  uint64_t seq2=send_report(&r2);
  row.ndelta=0; /* B wrote over X */
  assert(stale(&r2,seq2)==EFS_OK);
  red=nput&&put_img[SPAN_OFF]=='X';
  printf("; STALE for the next record: stored=%u byte at X='%c'",nput,nput?put_img[SPAN_OFF]:'-');
 }
 printf("\n");
 free(slot.data);
 return red;
}
int main(void)
{
 int pnone=partial(0),part=partial(2);
 printf("refused in part: nothing else %s, Y uploaded %s\n",pnone?"RED":"green",part?"RED":"green");
 int none=answered(0),dirty=answered(1),up=answered(2);
 printf("no lost answer: nothing else %s, Y dirty %s, Y uploaded %s\n",none?"RED":"green",dirty?"RED":"green",up?"RED":"green");
 int control=run(0),red=run(1);
 printf("control %s, superseded %s\n",control?"RED":"green",red?"RED: B's bytes replaced by A's X":"green");
 /* Three arms assert today's wrong outcome (row K527): a span gets no mark, so no verdict is asked and A's X is stored
  * again. The 1.2 mark and upload wait turn them, and this line is then rewritten. */
 if(!(part&&up&&red))printf("K527: a span arm is no longer red: rewrite this expectation\n");
 return pnone||!part||none||dirty||!up||control||!red;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k497s-') as d:
    c = Path(d) / 't.c'; c.write_text(code)
    from sanitize_env import cflags, wrap
    b = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-include', str(root / 'src/client/progress.h'), *cflags(),
                        '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(c), '-lpthread',
                        '-o', str(c.with_suffix(''))], capture_output=True, text=True)
    if b.returncode:
        sys.exit('build failed:\n' + b.stderr[-4000:])
    p = subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True, timeout=30)
    print(p.stdout, end='')
    if p.returncode:
        sys.exit(f'K497 superseded then STALE: FAIL (rc {p.returncode}) {p.stderr[-1500:]}')
print('K497 superseded then STALE: as expected today: controls and "Y dirty" keep the other mount\'s bytes, the three span arms do not (K527) PASS')
