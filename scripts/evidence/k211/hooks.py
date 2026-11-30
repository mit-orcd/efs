#!/usr/bin/env python3
"""K211: log lines for the second writer's failed fsync() and for what ends the state. Patches a copy of a tree.

hooks.py TREE (devel; run scripts/evidence/k190/trace_hooks.py TREE as well; never commit the patched tree), then
make efsd efs-fuse efs-mgmt tests/faults/efsd there. Added lines, with no other change; each carries t=, the host's
CLOCK_REALTIME at the call, because the daemons stamp a line when they write it:
  mount   k211 base-fail ino ci step rc     a flush could not read the chunk its partial write merges into: the
                                          chunk lookup, or the read of the chunk's data
          k211 put-fail ino ci rc           a flush could not store a chunk
  member  k211 gc-staged ino ci start       a chunk lookup met a committed publication stage not yet applied
          k211 gc-reply ino start rc        that lookup request ended with an error
          k211 rsv-open|resolve|release|catchup|fence   an O_APPEND reservation opened, or removed and by what
          k211 close-wait ino             the leader's O_APPEND cleanup waits: some descriptor still holds a lease
          k211 close-step ino open off    that cleanup runs, no lease left: open reservations it found
          k211 stage-applied ino ci size  a committed stage applied
          k211 bar-lane ino lane bar      one lane record rewritten, with its append bar (an open also sets it: the bar
                                          is rsv-open's watermark)
          k211 bar-retire ino               the rewrite that follows is the barrier retirement
          k211 write-check kind ino rc why  a write met a transaction's intent on the lane or inode row, or another
                                          transaction's stage on the chunk
          k211 prepare-refused kind key ino rc   a transaction PREPARE this member applied returned an error: the
                                          PREPARE's kind, the key's kind
A resolve, release or retirement line is written where the change is prepared; the lane's group applies it later.
"""
import sys
from pathlib import Path

LOG = 'void efs_telemetry_log(int critical, const char *format, ...);\n'
NOW = '''
#include <time.h>
static inline double k211_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}
'''
tree = Path(sys.argv[1])
path = text = None


def load(rel, declare=True):
    """The helper goes after the file's first include block, so its headers' feature macros are set."""
    global path, text
    path = tree / rel
    text = path.read_text()
    at = text.index('\n#include')
    at = text.index('\n', at + 1)
    text = text[:at] + NOW + (LOG if declare else '') + text[at:]


def after(anchor, add):
    global text
    assert text.count(anchor) == 1, (path.name, anchor, text.count(anchor))
    text = text.replace(anchor, anchor + add)


def before(anchor, add):
    global text
    assert text.count(anchor) == 1, (path.name, anchor, text.count(anchor))
    text = text.replace(anchor, add + anchor)


def sub(old, new):
    global text
    assert text.count(old) == 1, (path.name, old, text.count(old))
    text = text.replace(old, new)


def line(tag, fmt, args):
    return f'efs_telemetry_log(0, "k211 {tag} {fmt} t=%.6f\\n", {args}, k211_now());\n'


def errline(tag, fmt, args):
    return f'fprintf(stderr, "k211 {tag} {fmt} t=%.6f\\n", {args}, k211_now());\n'


U = '(unsigned long long)'

load('src/client/write.c', declare=False)
after('    int rc = efs_client_pull_chunks_range_absent(ino, ci, ci + 1, &absent);\n',
      '    if (rc != EFS_OK)\n        ' + errline('base-fail', 'ino=%llu ci=%u step=lookup rc=%d', f'{U}ino, ci, rc'))
sub('    return efs_client_fetch_published_chunk_obs(ino, ci, base, len, obs,\n'
    '                                                have_obs);\n',
    '    rc = efs_client_fetch_published_chunk_obs(ino, ci, base, len, obs, have_obs);\n'
    '    if (rc != EFS_OK)\n        ' + errline('base-fail', 'ino=%llu ci=%u step=data rc=%d', f'{U}ino, ci, rc')
    + '    return rc;\n')
after('        if (prc != EFS_OK && dcache_snapshot_committed_after(ino, ci, seq))\n            prc = EFS_OK;\n',
      '        if (prc != EFS_OK)\n            ' + errline('put-fail', 'ino=%llu ci=%u rc=%d', f'{U}ino, ci, prc'))
path.write_text(text)

load('src/server/raft_host.c')
after('        rc = efs_meta_pub_stage_visible(h->kv, ino, row->generation, ci,\n'
      '                                        host_txn_coord, h, pend);\n',
      '        if (rc == EFS_ERR_BUSY)\n            '
      + line('gc-staged', 'ino=%llu ci=%u start=%u', f'{U}ino, ci, start'))
after('    int held=efs_lease_any(h->kv,ino,rd64be(identity));\n    if(held<0)return held;\n',
      '    if(held)\n        ' + line('close-wait', 'ino=%llu', f'{U}ino'))
after('    rc=efs_meta_apply_append_open(h->kv,ino,&offset,&length,&n);\n',
      '    ' + line('close-step', 'ino=%llu open=%u off=%llu', f'{U}ino, (unsigned)n, {U}(n?offset:0)'))
before('    out->status = rc_to_inode_status(rc);\n    out->primary_id = host_reply_hint(rc, hint);\n    t1 = now_ns();\n'
       '    if (t1 - t0 > 20000000ull) {\n        static uint64_t last_ns, slow; /* shared by every connection thread */\n',
       '    if (rc != EFS_OK)\n        ' + line('gc-reply', 'ino=%llu start=%u rc=%d', f'{U}ino, start, rc'))
path.write_text(text)

load('src/meta/meta_apply/attr.c')
after('        if (!upd(&ln, arg))\n            continue;\n',
      '        ' + line('bar-lane', 'ino=%llu lane=%u bar=%llu', f'{U}ino, i, {U}ln.append_bar'))
path.write_text(text)

load('src/meta/meta_apply/append.c')
before('    for (uint32_t i = 0; i < plan->count; ++i) {\n        int rc = ops->prepare(ctx, t, &plan->parts, &plan->images[i]);\n',
       '    ' + line('rsv-open', 'ino=%llu off=%llu len=%llu nopen=%u watermark=%llu',
                 f'{U}row.ino, {U}reservation.off, {U}reservation.len, (unsigned)cursor.nopen, {U}cursor.watermark'))
after('    if (cur.nopen == 0)\n        return EFS_ERR_PROTO;\n    cur.nopen--;\n',
      '    ' + line('rsv-resolve', 'ino=%llu off=%llu len=%llu outcome=%d nopen=%u',
                f'{U}ino, {U}rsv.off, {U}rsv.len, outcome, (unsigned)cur.nopen'))
after('    cur.nopen--;cur.watermark=off;\n',
      '    ' + line('rsv-release', 'ino=%llu off=%llu nopen=%u', f'{U}ino, {U}off, (unsigned)cur.nopen'))
after('        cur.nopen-=scan.count;cur.frontier=scan.frontier;\n',
      '        ' + line('rsv-catchup', 'ino=%llu done=%u nopen=%u frontier=%llu published=%llu',
                    f'{U}ino, (unsigned)scan.count, (unsigned)cur.nopen, {U}cur.frontier, {U}published'))
before('    if(rc==EFS_OK)rc=fence_lane_bits(kv,ino,row.generation,row.active_lanes,\n'
       '                                    append_bar_clr,NULL,items,&n,kl,vl);\n',
       '    ' + line('bar-retire', 'ino=%llu', f'{U}ino'))
before('            rc = efs_meta_apply_append_resolve(kv, acc.ino[i], acc.off[i],\n'
       '                                               EFS_META_APPEND_FENCED_HOLE);\n',
       '            ' + line('rsv-fence', 'ino=%llu off=%llu', f'{U}acc.ino[i], {U}acc.off[i]'))
path.write_text(text)

load('src/meta/meta_apply/pub_stage.c')
after('    rc = publish_inner_as(kv, &p, &del, &self);\n',
      '    if (rc == EFS_OK)\n        ' + line('stage-applied', 'ino=%llu ci=%u size=%llu',
                                              f'{U}p.ino, p.chunk_index, {U}p.new_size'))
path.write_text(text)
load('src/meta/meta_apply/rows.c')
sub('        return efs_txn_key_exclusive(kv, key, kl);\n    case EFS_KV_KIND_CHUNK:\n',
    '        {\n            int xrc = efs_txn_key_exclusive(kv, key, kl);\n            if (xrc != EFS_OK)\n                '
    + line('write-check', 'kind=%u ino=%llu rc=%d why=row-intent', f'(unsigned)key[2], {U}(kl >= 11 ? rd64(key + 3) : 0), xrc')
    + '            return xrc;\n        }\n    case EFS_KV_KIND_CHUNK:\n')
after('            int rc = efs_txn_key_exclusive(kv, lane_key, sizeof(lane_key));\n            struct efs_txid owner;\n'
      '            if (rc != EFS_OK)\n',
      '                return (' + line('write-check', 'kind=%u ino=%llu rc=%d why=lane-intent',
                                       f'(unsigned)key[2], {U}rd64(key + 3), rc').rstrip(';\n') + ', rc);\n'
      '            if (rc != EFS_OK)\n')
sub('            return self && !memcmp(owner.bytes, self->bytes, EFS_TXN_ID_LEN)\n',
    '            if (!self || memcmp(owner.bytes, self->bytes, EFS_TXN_ID_LEN))\n                '
    + line('write-check', 'kind=%u ino=%llu rc=%d why=stage-owner', f'(unsigned)key[2], {U}rd64(key + 3), (int)EFS_ERR_BUSY')
    + '            return self && !memcmp(owner.bytes, self->bytes, EFS_TXN_ID_LEN)\n')
path.write_text(text)

load('src/meta/txn.c')
sub('int efs_txn_apply_prepare(struct efs_kv *kv, int kind,', 'static int k211_prepare(struct efs_kv *kv, int kind,')
text += '''
int efs_txn_apply_prepare(struct efs_kv *kv, int kind, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, const uint8_t *pay, uint32_t plen)
{
    int rc = k211_prepare(kv, kind, t, p, key, klen, pay, plen);
    if (rc != EFS_OK && key && klen >= 11)
        ''' + line('prepare-refused', 'kind=%d key=%u ino=%llu rc=%d',
                   f'kind, (unsigned)key[2], {U}rd64(key + 3), rc') + '''    return rc;
}
'''
path.write_text(text)
print('patched', tree)
