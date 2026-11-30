#!/usr/bin/env python3
"""Evidence only, never committed to a build: in a throwaway copy of the tree, make every REPORT that carries the file
named in $EFS_FAULT_REPORT_LOST_FILE end with no known outcome (EFS_ERR_IO, nothing sent), in a fault client. Used by
unknown_drain.py. waiter=1 in the line: a write() waiting for cache
room sent it. The file may hold "<ino> once": then, of the REPORTs such a write() sends, only the first is lost.
Usage: python3 report_lost_patch.py TREE, then make tests/faults/fullwait-client there."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/write.c'
s = p.read_text()
anchor = ('                               int sync, const struct efs_report_pubid *pubid)\n{\n#if EFS_FAULTS\n'
          '    uint32_t withheld = 0;\n')
assert s.count(anchor) == 1, 'report_send_records not found'
fault = r'''                               int sync, const struct efs_report_pubid *pubid)
{
#if EFS_FAULTS
    const char *lost = getenv("EFS_FAULT_REPORT_LOST_FILE");
    FILE *lf = lost ? fopen(lost, "r") : NULL;
    if (lf) {
        unsigned long long want = 0;
        char mode[8] = "";
        int hit = 0;
        if (fscanf(lf, "%llu %7s", &want, mode) < 1)
            want = 0;
        fclose(lf);
        for (uint32_t i = 0; want && i < n; ++i)
            hit |= records[i].ino == (efs_ino_t)want;
        for (uint32_t i = 0; want && i < ni; ++i)
            hit |= inodes[i].ino == (efs_ino_t)want;
        /* "once": of the REPORTs a waiting write() sends, only the first is lost; all others stay lost. */
        static int waiter_asked;
        if (hit && !strcmp(mode, "once") && efs_buf_pressure_self() && __atomic_fetch_add(&waiter_asked, 1, __ATOMIC_RELAXED))
            hit = 0;
        if (hit) {
            fprintf(stderr, "report-lost-fault ino=%llu records=%u sync=%d waiter=%d\n", want, n, sync,
                    efs_buf_pressure_self() != NULL);
            return EFS_ERR_IO;
        }
    }
    uint32_t withheld = 0;
'''
p.write_text(s.replace(anchor, fault))
print('patched', p)
