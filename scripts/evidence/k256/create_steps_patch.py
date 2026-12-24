#!/usr/bin/env python3
"""K256 probe for a SCRATCH tree, never committed into src: create_steps_patch.py TREE
Adds, per efsd: the handling time of every request by message type (src/server/handler.c) and the stages of
host_create_ex(); printed as one cumulative `kp-obs {...}` line beside batch-obs (EFS_BATCH_OBS=1, every 5 s)."""
import sys
from pathlib import Path

t = Path(sys.argv[1])
HEADER = r'''/* K256 probe: cumulative count, sum and 1 ms bins (the last bin is >= 63 ms) */
#include <stdio.h>
#include <stdint.h>
struct kp_acc { uint64_t n, sum, bin[64]; };
extern struct kp_acc kp_type[512], kp_stage[8]; /* 256 + op: a RAFT_MKFS request by its command byte */
static inline void kp_add(struct kp_acc *a, uint64_t us)
{
    __atomic_add_fetch(&a->n, 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&a->sum, us, __ATOMIC_RELAXED);
    __atomic_add_fetch(&a->bin[us / 1000 < 63 ? us / 1000 : 63], 1, __ATOMIC_RELAXED);
}
struct kp_req { uint8_t type, op; uint64_t t0; };
static inline void kp_req_end(struct kp_req *r)
{
    const uint64_t us = efs_batch_obs_now_us() - r->t0;
    kp_add(&kp_type[r->type], us);
    if (r->type == 95)
        kp_add(&kp_type[256 + r->op], us);
    if (r->type != 93 && r->type != 94) /* one line per client request, not per Raft frame */
        fprintf(stderr, "kp-t %llu %llu %u %u\n", (unsigned long long)r->t0, (unsigned long long)us, r->type, r->op);
}
struct kp_cr { uint64_t t[5]; };
static inline void kp_cr_end(struct kp_cr *c)
{
    if (!c->t[4])
        return; /* not the one-entry create path */
    const uint64_t end = efs_batch_obs_now_us();
    for (int i = 0; i < 4; i++)
        kp_add(&kp_stage[i], c->t[i + 1] - c->t[i]);
    kp_add(&kp_stage[4], end - c->t[4]);
    kp_add(&kp_stage[5], end - c->t[0]);
}
'''
DUMP = r'''struct kp_acc kp_type[512], kp_stage[8];
static void kp_dump(FILE *out)
{
    fprintf(out, "kp-obs {\"mono_us\":%llu", (unsigned long long)efs_batch_obs_now_us());
    for (int i = 0; i < 520; i++) {
        struct kp_acc *a = i < 512 ? &kp_type[i] : &kp_stage[i - 512];
        if (!a->n)
            continue;
        fprintf(out, ",\"%s%d\":[%llu,%llu", i < 512 ? "t" : "s", i < 512 ? i : i - 512,
                (unsigned long long)a->n, (unsigned long long)a->sum);
        for (int b = 0; b < 64; b++)
            fprintf(out, ",%llu", (unsigned long long)a->bin[b]);
        fputc(']', out);
    }
    fputs("}\n", out);
}

'''


def sub(s, old, new):
    assert s.count(old) == 1, (old, s.count(old))
    return s.replace(old, new)


(t / 'src/server/kp_probe.h').write_text(HEADER)
p = t / 'src/server/handler.c'
s = p.read_text()
s = sub(s, '        int not_running = server_answer_not_running(',
        '        __attribute__((cleanup(kp_req_end))) struct kp_req kp_r = {\n'
        '            type, type != 95 || payload_len < 2 ? 0 : ((const uint8_t *)payload)[1] != 9 || payload_len < 3 ?\n'
        '            ((const uint8_t *)payload)[1] : 200 + ((const uint8_t *)payload)[2], efs_batch_obs_now_us()};\n'
        '        int not_running = server_answer_not_running(')
s = sub(s, '#include "efs/protocol.h"\n', '#include "efs/protocol.h"\n#include "efs/batch_obs.h"\n#include "kp_probe.h"\n')
p.write_text(s)

p = t / 'src/server/raft_host.c'
s = p.read_text()
s = sub(s, '#include "apply_wait.h"\n', '#include "apply_wait.h"\n#include "efs/batch_obs.h"\n#include "kp_probe.h"\n')
s = sub(s, 'static void host_periodic_render(', DUMP + 'static void host_periodic_render(')
s = sub(s, '    efs_batch_obs_dump_to(out, efs_batch_obs_now_us());\n',
        '    efs_batch_obs_dump_to(out, efs_batch_obs_now_us());\n    kp_dump(out);\n')
a = s.index('static void host_create_ex(')
b = s.index('\nstatic void host_create(', a)
f = s[a:b]
f = sub(f, '    struct efs_raft_host *h = g_host;\n',
        '    struct efs_raft_host *h = g_host;\n'
        '    __attribute__((cleanup(kp_cr_end))) struct kp_cr kp_c = {{efs_batch_obs_now_us()}};\n')
# t1: parent's ReadIndex and row read done; t2: admitted, looked up, inode picked; t3: appended; t4: applied
f = sub(f, '    if (rc == EFS_OK) {\n        dsh = efs_kv_dentry_shard(',
        '    kp_c.t[1] = efs_batch_obs_now_us();\n    if (rc == EFS_OK) {\n        dsh = efs_kv_dentry_shard(')
f = sub(f, '            rc = host_propose(h, dg, cmd, clen, &idx, &term, &hint);\n',
        '            kp_c.t[2] = efs_batch_obs_now_us(), rc = host_propose(h, dg, cmd, clen, &idx, &term, &hint),\n'
        '            kp_c.t[3] = efs_batch_obs_now_us();\n')
f = sub(f, '            rc = host_wait_verdict(h, dg, idx, term, &hint);\n',
        '            rc = host_wait_verdict(h, dg, idx, term, &hint), kp_c.t[4] = efs_batch_obs_now_us();\n')
p.write_text(s[:a] + f + s[b:])
print('patched')
