#!/usr/bin/env python3
"""Probe for a SCRATCH tree, never committed into src: probe.py TREE
K256's create_steps_patch.py (per-type handling time, create stages, one kp-obs line beside batch-obs), then:
kp s6 = wait for h->mu, s7 = hold of h->mu, s8 = apply of one entry, s9 = create requests in service (value x 1000,
so bin b is b requests), pumpcpu_us = the pump thread's CPU time. K256's line per request is removed."""
import subprocess, sys
from pathlib import Path

t = Path(sys.argv[1])
subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / 'k256/create_steps_patch.py'), str(t)],
               check=True)


def sub(s, old, new, count=1):
    assert s.count(old) == count, (old, s.count(old))
    return s.replace(old, new)


p = t / 'src/server/kp_probe.h'
s = p.read_text()
s = sub(s, 'kp_stage[8]; /*', 'kp_stage[12];\nextern unsigned kp_serving; /*')
a = s.index('    if (r->type != 93 && r->type != 94)')
b = s.index('struct kp_cr')
s = s[:a] + '''    if (r->type == 125)
        __atomic_sub_fetch(&kp_serving, 1, __ATOMIC_RELAXED);
}
''' + s[b:]
p.write_text(s)

(t / 'src/server/kp_mu.h').write_text(r'''/* h->mu of raft_host.c only: wait (s6) and hold (s7). A condition wait ends one hold and starts the next. */
#include <pthread.h>
static pthread_mutex_t *kp_mu;
static __thread uint64_t kp_since;
static pthread_t kp_pump;
static int kp_pump_set;
static inline void kp_held_end(void) { kp_add(&kp_stage[7], efs_batch_obs_now_us() - kp_since); }
static inline int kp_lock(pthread_mutex_t *m)
{
    if (m != kp_mu)
        return pthread_mutex_lock(m);
    const uint64_t t = efs_batch_obs_now_us();
    int rc = pthread_mutex_lock(m);
    kp_since = efs_batch_obs_now_us();
    kp_add(&kp_stage[6], kp_since - t);
    return rc;
}
static inline int kp_trylock(pthread_mutex_t *m)
{
    int rc = pthread_mutex_trylock(m);
    if (!rc && m == kp_mu)
        kp_since = efs_batch_obs_now_us();
    return rc;
}
static inline int kp_unlock(pthread_mutex_t *m)
{
    if (m == kp_mu)
        kp_held_end();
    return pthread_mutex_unlock(m);
}
static inline int kp_cwait(pthread_cond_t *c, pthread_mutex_t *m)
{
    if (m == kp_mu)
        kp_held_end();
    int rc = pthread_cond_wait(c, m);
    if (m == kp_mu)
        kp_since = efs_batch_obs_now_us();
    return rc;
}
static inline int kp_ctimed(pthread_cond_t *c, pthread_mutex_t *m, const struct timespec *at)
{
    if (m == kp_mu)
        kp_held_end();
    int rc = pthread_cond_timedwait(c, m, at);
    if (m == kp_mu)
        kp_since = efs_batch_obs_now_us();
    return rc;
}
#define pthread_mutex_lock(m) kp_lock(m)
#define pthread_mutex_trylock(m) kp_trylock(m)
#define pthread_mutex_unlock(m) kp_unlock(m)
#define pthread_cond_wait(c, m) kp_cwait(c, m)
#define pthread_cond_timedwait(c, m, at) kp_ctimed(c, m, at)
''')

p = t / 'src/server/raft_host.c'
s = p.read_text()
s = sub(s, '#include "kp_probe.h"\n', '#include "kp_probe.h"\n#include "kp_mu.h"\n')
s = sub(s, 'struct kp_acc kp_type[512], kp_stage[8];', 'struct kp_acc kp_type[512], kp_stage[12];\nunsigned kp_serving;')
s = sub(s, 'i < 520; i++', 'i < 524; i++')
s = sub(s, '    fputs("}\\n", out);\n}', '''    struct timespec cpu = {0};
    clockid_t cid;
    if (kp_pump_set && !pthread_getcpuclockid(kp_pump, &cid))
        clock_gettime(cid, &cpu);
    fprintf(out, ",\\"pumpcpu_us\\":%llu}\\n",
            (unsigned long long)cpu.tv_sec * 1000000 + cpu.tv_nsec / 1000);
}''')
s = sub(s, '    struct efs_raft_host *h = arg;\n    uint64_t last_tick_us = 0;\n',
        '    struct efs_raft_host *h = arg;\n    kp_pump = pthread_self();\n    kp_pump_set = 1;\n    uint64_t last_tick_us = 0;\n')
s = sub(s, '    pthread_mutex_init(&h->mu, NULL);\n', '    pthread_mutex_init(&h->mu, NULL);\n    kp_mu = &h->mu;\n')
end = s.index('\n}\n', s.index('static int host_apply(void *app,')) + 3
s = s[:end] + '''
static int kp_apply(void *app, uint64_t index, uint64_t term, const uint8_t *cmd, uint32_t clen)
{
    const uint64_t t0 = efs_batch_obs_now_us();
    int rc = host_apply(app, index, term, cmd, clen);
    kp_add(&kp_stage[8], efs_batch_obs_now_us() - t0);
    return rc;
}
''' + s[end:]
s = sub(s, 'cfg.apply = host_apply;', 'cfg.apply = kp_apply;')
p.write_text(s)

p = t / 'src/server/handler.c'
s = p.read_text()
a = s.index('__attribute__((cleanup(kp_req_end))) struct kp_req kp_r')
end = s.index('efs_batch_obs_now_us()};\n', a) + len('efs_batch_obs_now_us()};\n')
s = s[:end] + '''        if (kp_r.type == 125)
            kp_add(&kp_stage[9], 1000ull * __atomic_add_fetch(&kp_serving, 1, __ATOMIC_RELAXED));
''' + s[end:]
p.write_text(s)
s = p.read_text()
s = sub(s, '        if (kp_r.type == 125)\n            kp_add', '''        if (kp_r.type == 125)
            kp_r.op = payload_len > 4444 && !((const uint8_t *)payload)[4444]; /* 1 = submit, 0 = probe */
        if (kp_r.type == 125 && kp_r.op)
            kp_add''')
p.write_text(s)
h = t / 'src/server/kp_probe.h'
h.write_text(sub(h.read_text(), 'if (r->type == 125)\n        __atomic_sub', 'if (r->type == 125 && r->op)\n        __atomic_sub'))
print('probe48 patched')
