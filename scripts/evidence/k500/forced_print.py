#!/usr/bin/env python3
"""Scratch-build print for forced.py: every record a REPORT sends, with the base it carries, the entry's base at that
moment and the base of the object's PUT.
usage: forced_print.py TREE"""
from pathlib import Path
import sys

w = Path(sys.argv[1]) / 'src/client/write.c'
s = w.read_text()
a = '                dcache_cycle_sent(&crecs[k], cseq[k]);\n'
assert s.count(a) == 1
s = s.replace(a, a + '            k500_print(crecs, cn);\n')
decl = 'static uint64_t dcache_base_gen_of(efs_ino_t ino, uint32_t ci, uint64_t fallback);\n'
assert s.count(decl) == 1
s = s.replace(decl, decl + 'static void k500_print(const struct efs_chunk_rec *recs, uint32_t n);\n')
defn = 'static uint64_t dcache_base_gen_of(efs_ino_t ino, uint32_t ci, uint64_t fallback)\n{\n'
assert s.count(defn) == 1
s = s.replace(defn, '''static void k500_print(const struct efs_chunk_rec *recs, uint32_t n)
{
    for (uint32_t k = 0; k < n; ++k) {
        uint32_t ks = dcache_slot(recs[k].ino, recs[k].chunk_index);
        uint64_t entry = 0, put = 0;
        pthread_mutex_lock(dcache_mu(ks));
        struct dcache_ent *ke = dcache_find_meta(ks, recs[k].ino, recs[k].chunk_index);
        if (ke) {
            entry = ke->base_gen;
            put = ke->object_gen == recs[k].chunk_generation ? ke->object_span_base_gen : 0;
        }
        pthread_mutex_unlock(dcache_mu(ks));
        fprintf(stderr, "k500 record ci=%u object=%llx record_base=%llx entry_base=%llx put_base=%llx delta_len=%u\\\\n",
                recs[k].chunk_index, (unsigned long long)recs[k].chunk_generation,
                (unsigned long long)recs[k].base_gen, (unsigned long long)entry, (unsigned long long)put,
                recs[k].delta_len);
    }
}

''' + defn)
# The REPORT of the older object while the next flush sits between moving the base and its PUT. No system call on the
# same file can send it there (the kernel holds the file's lock over the write()), so the flushing thread sends it, when
# the file $EFS_FAULT_U1_HOLD.report exists. A background REPORT of the whole mount is what could send it in the product.
hold = '    int held = u1_fault_hold("detached", ino, ci);\n'
assert s.count(hold) == 1
s = s.replace(hold, '''    {
        char trigger[600];
        const char *base = getenv("EFS_FAULT_U1_HOLD");
        if (base && snprintf(trigger, sizeof(trigger), "%s.report", base) < (int)sizeof(trigger) && !unlink(trigger)) {
            fprintf(stderr, "k500 report sent from the flush, base %llx\\n", (unsigned long long)bg);
            fprintf(stderr, "k500 report rc=%d\\n", efs_client_report_dirty_ino(ino, 1));
        }
    }
''' + hold)
# While $EFS_FAULT_U1_HOLD.defer exists no REPORT takes records (the writes' marks stay), except the one the trigger
# above sends: the older object stays unreported for as long as the arm needs.
i = s.index('static int report_dirty_ino_run(efs_ino_t only_ino, int sync')
i = s.index('\n{\n', i) + 3
s = s[:i] + '''    {
        char defer[600];
        const char *base = getenv("EFS_FAULT_U1_HOLD");
        if (!t_k500_force && base && snprintf(defer, sizeof(defer), "%s.defer", base) < (int)sizeof(defer) &&
            !access(defer, F_OK))
            return EFS_OK;
    }
''' + s[i:]
s = s.replace(decl, decl + 'static __thread int t_k500_force;\n')
s = s.replace('            fprintf(stderr, "k500 report rc=%d\\n", efs_client_report_dirty_ino(ino, 1));\n',
              '            t_k500_force = 1;\n'
              '            fprintf(stderr, "k500 report rc=%d\\n", efs_client_report_dirty_ino(ino, 1));\n'
              '            t_k500_force = 0;\n')
assert s.count('t_k500_force') == 4
w.write_text(s)
print('record print in', sys.argv[1])
