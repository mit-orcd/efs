"""Measure admission apply in an unpacked source tree. No changes to disk or wire formats.

Each process emits admit-apply.tsv at exit. Eight consecutive absolute timestamps
(entry_ns through exit_ns) use the member's own CLOCK_MONOTONIC. The six
following durations are disjoint sums inside dispatch over the whole command.
Unfinished attempts remain visible, including early exit before apply_begin.
"""
from pathlib import Path


_APPLY_HOST = r'''
/* The ticket implementation records six disjoint call totals during dispatch. */
extern __thread uint64_t *admit_apply_parts;
struct admit_apply_sample {
    uint64_t index, term, entry, begin, begun, dispatch, dispatched, end, ended, exit;
    uint64_t parts[6];
    unsigned group, n, ready;
    int rc, ret;
};
#define ADMIT_APPLY_CAP 262144u
static struct admit_apply_sample admit_applies[ADMIT_APPLY_CAP];
static unsigned admit_apply_next;

static uint64_t admit_apply_clock(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec;
}

static struct admit_apply_sample *admit_apply_open(struct host_group *g, uint64_t index,
                                                   uint64_t term, const uint8_t *cmd, uint32_t clen)
{
    if (!cmd || !clen || (cmd[0] != EFS_MD_CMD_PUT_TICKET_ADMIT &&
                          cmd[0] != EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH))
        return NULL;
    uint64_t entry = admit_apply_clock();
    unsigned i = __atomic_fetch_add(&admit_apply_next, 1, __ATOMIC_RELAXED);
    if (i >= ADMIT_APPLY_CAP)
        return NULL;
    struct admit_apply_sample *p = &admit_applies[i];
    p->entry = entry;
    p->group = g->group;
    p->term = term;
    p->index = index;
    p->n = cmd[0] == EFS_MD_CMD_PUT_TICKET_ADMIT ? 1u :
            (clen >= 3 ? ((unsigned)cmd[1] << 8) | cmd[2] : 0u);
    p->rc = p->ret = INT_MIN;
    return p;
}

static void admit_apply_close(struct admit_apply_sample **slot)
{
    struct admit_apply_sample *p = *slot;
    if (p) {
        p->exit = admit_apply_clock();
        __atomic_store_n(&p->ready, 1, __ATOMIC_RELEASE);
    }
}

__attribute__((destructor)) static void admit_apply_dump(void)
{
    unsigned count = __atomic_load_n(&admit_apply_next, __ATOMIC_ACQUIRE);
    if (!count)
        return;
    FILE *f = fopen("admit-apply.tsv", "wx");
    if (!f) {
        perror("admit-apply.tsv");
        return;
    }
    fputs("group\tindex\tterm\tn\trc\tret\tentry_ns\tbegin_ns\tbegun_ns\tdispatch_ns\t"
          "dispatched_ns\tend_ns\tended_ns\texit_ns\tsession_ns\tticket_get_ns\tlane_seq_ns\t"
          "stream_count_ns\tprefix_scan_ns\tkv_batch_ns\n", f);
    if (count > ADMIT_APPLY_CAP)
        fprintf(f, "overflow\t%u\n", count);
    for (unsigned i = 0; i < count && i < ADMIT_APPLY_CAP; i++) {
        struct admit_apply_sample *p = &admit_applies[i];
        if (!__atomic_load_n(&p->ready, __ATOMIC_ACQUIRE)) {
            fprintf(f, "unfinished\t%u\n", i);
            continue;
        }
        fprintf(f, "%u\t%llu\t%llu\t%u\t%d\t%d", p->group, (unsigned long long)p->index,
                (unsigned long long)p->term, p->n, p->rc, p->ret);
        uint64_t times[] = {p->entry, p->begin, p->begun, p->dispatch, p->dispatched,
                            p->end, p->ended, p->exit};
        for (unsigned j = 0; j < 8; j++)
            fprintf(f, "\t%llu", (unsigned long long)times[j]);
        for (unsigned j = 0; j < 6; j++)
            fprintf(f, "\t%llu", (unsigned long long)p->parts[j]);
        fputc('\n', f);
    }
    if (ferror(f)) perror("write admit-apply.tsv");
    if (fclose(f)) perror("close admit-apply.tsv");
}
'''

_APPLY_TICKET = r'''
#include <time.h>
__thread uint64_t *admit_apply_parts;
static uint64_t admit_ticket_clock(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec;
}
'''


def add_apply_probe():
    if Path('.git').exists():
        raise SystemExit('Use a disposable source tree')
    host = Path('src/server/raft_host.c')
    ticket = Path('src/meta/put_ticket.c')
    h = host.read_text()
    t = ticket.read_text()
    if 'admit_apply_parts' in h or 'admit_apply_parts' in t:
        raise ValueError('Apply probe already present')

    def replace(text, a, b):
        if text.count(a) != 1:
            raise ValueError('Review apply probe anchor ' + a[:72])
        return text.replace(a, b)

    start = 'static int host_apply(void *app, uint64_t index, uint64_t term,'
    h = replace(h, start, _APPLY_HOST + '\n' + start)
    h = replace(h, '    EFS_METRIC_SCOPE(EM_APPLY);', '''    __attribute__((cleanup(admit_apply_close))) struct admit_apply_sample *measure_apply =
        admit_apply_open(app, index, term, cmd, clen);
    EFS_METRIC_SCOPE(EM_APPLY);''')
    for name, call in [('begin', 'int scope_rc=efs_kv_lsm_apply_begin(h->kv);'),
                       ('end', 'int committed=efs_kv_lsm_apply_end(h->kv,ret==EFS_OK?&cursor:NULL);')]:
        indent = '    ' if name == 'begin' else '        '
        done = 'begun' if name == 'begin' else 'ended'
        h = replace(h, indent + call,
                    f'{indent}if (measure_apply) measure_apply->{name} = admit_apply_clock();\n'
                    f'{indent}{call}\n'
                    f'{indent}if (measure_apply) measure_apply->{done} = admit_apply_clock();')

    # The braces keep the dispatch and all instrumentation inside the fault-build else.
    h = replace(h, '    rc = host_apply_dispatch(h, index, term, g->group, cmd, clen);', '''    {
        uint64_t *saved_parts = admit_apply_parts;
        admit_apply_parts = measure_apply ? measure_apply->parts : NULL;
        if (measure_apply) measure_apply->dispatch = admit_apply_clock();
        rc = host_apply_dispatch(h, index, term, g->group, cmd, clen);
        if (measure_apply) measure_apply->dispatched = admit_apply_clock();
        admit_apply_parts = saved_parts;
    }''')
    anchor = '    host_rec_apply_end(h, scope_rc == EFS_OK && ret == EFS_OK);'
    h = replace(h, anchor, anchor + '''
    if (measure_apply) {
        measure_apply->rc = rc;
        measure_apply->ret = ret;
    }''')

    a = t.index('static int insert_ticket(')
    b = t.index('int efs_put_ticket_publish_item(', a)
    chunk = t[a:b]
    timed = [
        'rc =\n        efs_session_accept(kv, ticket_shard(t), t->id.client_uuid, t->id.session_epoch);',
        'rc = efs_put_ticket_get(kv, t, &state);',
        'rc = efs_meta_apply_lane_seq(kv, t->ino, t->inode_gen, t->ci, &stamp);',
        'int rc = stream_count(kv, key, &live);',
        'rc = efs_kv_scan_prefix(kv, key, 31, scan_ticket, &same);',
        'return efs_kv_batch(kv, items, n);',
    ]
    for i, statement in enumerate(timed):
        line = statement.replace('return ', 'rc = ')
        replacement = (f'uint64_t part{i} = admit_apply_parts ? admit_ticket_clock() : 0;\n'
                       f'    {line}\n'
                       f'    if (admit_apply_parts) admit_apply_parts[{i}] += admit_ticket_clock() - part{i};')
        if statement.startswith('return '):
            replacement += '\n    return rc;'
        chunk = replace(chunk, statement, replacement)
    t = t[:a] + _APPLY_TICKET + '\n' + chunk + t[b:]
    host.write_text(h)
    ticket.write_text(t)


add_apply_probe()
