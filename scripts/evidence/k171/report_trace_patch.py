"""report_trace_patch.py [sent-first | report-next]: run at the root of a THROWAWAY copy of the tree, never of a checkout to commit.

Adds trace lines to the client: each ask for a REPORT (the line of the call in write.c), each snapshot's content,
each file the flush thread takes, each close()'s flush. `sent-first` also applies a variant that is not product code:
the idle ask only for a file this mount has already sent a REPORT for. `report-next` applies another: no idle ask
while a thread runs the data flush of efs_append_flush_report (close(), fsync() and the other calls that flush a file and
then send its REPORT). As it stands it asks nobody when that flush fails: a measurement, not a build. Applies to 9c81ce0d3 (no variant) and d623f15cb; build with `make tests/faults/efsd efs-fuse efs-mgmt` and sum up with report_trace_sum.py."""
import re, sys
from pathlib import Path
def sub(p, a, b):
    p = Path(p); t = p.read_text(); assert t.count(a) == 1, (str(p), a); p.write_text(t.replace(a, b))
w = Path('src/client/write.c'); out = []; calls = 0
for n, line in enumerate(w.read_text().split('\n'), 1):
    m = re.match(r'^(\s+)(meta_flush_enqueue|meta_flush_enqueue_in|meta_flush_queue|report_idle_ask|report_release)\((.*)\);$', line)
    if m:
        arg = m[3].split(',')[0] if m[2] != 'report_release' else 'only_ino'
        line = f'{m[1]}{{ fprintf(stderr, "k171a-call line={n} f={m[2]} ino=%llu\\n", (unsigned long long)({arg})); {m[2]}({m[3]}); }}'
        calls += 1
    out.append(line)
w.write_text('\n'.join(out)); print('call sites traced', calls)
sub(w, '\n    in = report_claim_sizes(crecs, cseq, &cn, irecs, icap, in, usent, &nusent, &uheld, &nuheld);\n',
 '\n    in = report_claim_sizes(crecs, cseq, &cn, irecs, icap, in, usent, &nusent, &uheld, &nuheld);\n'
 '    fprintf(stderr, "k171a-snap only=%llu sync=%d cn=%u in=%u held=%u size=%llu\\n", (unsigned long long)only_ino, sync, (unsigned)cn, (unsigned)in, (unsigned)nuheld, (unsigned long long)(in ? irecs[0].size : 0));\n')
sub('src/client/efs_fuse/main.c', 'static void ll_flush(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)\n{\n',
 'static void ll_flush(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)\n{\n    fprintf(stderr, "k171a-flush ino=%llu\\n", (unsigned long long)ino);\n')
sub(w, '        /* Phase 2b: background flush reports dirty state via RPC. */\n',
 '        fprintf(stderr, "k171a-deq ino=%llu\\n", (unsigned long long)ino);\n')
if sys.argv[1:] == ['sent-first']:
    # ask only when a REPORT of this file was already sent (an inode record left this mount)
    sub(w, 'static void report_idle_ask(efs_ino_t ino)\n{\n',
     'static uint64_t k171_sent[1 << 16]; /* the inode itself: no false "sent"; files are new in these runs */\n'
     '#define K171_H(i) ((uint32_t)(((uint64_t)(i) * 0x9E3779B97F4A7C15ull) >> 48))\n'
     'static int k171_was_sent(efs_ino_t ino) {\n'
     '    int y = __atomic_load_n(&k171_sent[K171_H(ino)], __ATOMIC_ACQUIRE) == (uint64_t)ino;\n'
     '    if (!y) fprintf(stderr, "k171a-suppressed ino=%llu\\n", (unsigned long long)ino);\n'
     '    return y;\n}\n\nstatic void report_idle_ask(efs_ino_t ino)\n{\n')
    sub(w, '    pthread_mutex_unlock(&g_client.dirty_mu);\n    if (ask)\n', '    pthread_mutex_unlock(&g_client.dirty_mu);\n    if (ask && k171_was_sent(ino))\n')
    sub(w, 'if (g_client.meta_flush_started && !put_win_busy(ino))\n', 'if (g_client.meta_flush_started && !put_win_busy(ino) && k171_was_sent(ino))\n')
    sub(w, '    if (dcache_trace_on()) {\n        for (uint32_t k = 0; k < cn; k++)\n',
     '    for (uint32_t k = 0; k < in; k++)\n        __atomic_store_n(&k171_sent[K171_H(irecs[k].ino)], (uint64_t)irecs[k].ino, __ATOMIC_RELEASE);\n    if (dcache_trace_on()) {\n        for (uint32_t k = 0; k < cn; k++)\n')
if sys.argv[1:] == ['report-next']:
    sub(w, 'static void report_idle_ask(efs_ino_t ino)\n{\n',
     '__thread int k171_report_next; /* this thread sends the file\'s REPORT when its flush ends */\n\n'
     'static void report_idle_ask(efs_ino_t ino)\n{\n'
     '    if (k171_report_next) { fprintf(stderr, "k171a-suppressed ino=%llu\\n", (unsigned long long)ino); return; }\n')
    sub('src/client/efs_fuse/append.c', '    rc = efs_dcache_flush_ino(ino);\n    if(profile)t3=stats_now_ms();\n',
     '    { extern __thread int k171_report_next; k171_report_next = 1; rc = efs_dcache_flush_ino(ino); k171_report_next = 0; }\n    if(profile)t3=stats_now_ms();\n')
