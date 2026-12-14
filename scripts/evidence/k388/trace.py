#!/usr/bin/env python3
# K388 trace, scratch tree only: size claims and append offsets (members), write request lengths (mount).
def rep(p, a, b):
    t = open(p).read(); assert t.count(a) == 1, (p, a); open(p, 'w').write(t.replace(a, b))
rep('src/meta/meta_apply/publish.c', "        ln.max_end = max_u64(ln.max_end, p->new_size);\n",
    "        ln.max_end = max_u64(ln.max_end, p->new_size);\n"
    "    fprintf(stderr, \"K388 pub ino=%llu ci=%u new_size=%llu lane_max=%llu epoch=%llu fenced=%llu gen=%llu\\n\",\n"
    "            (unsigned long long)p->ino, p->chunk_index, (unsigned long long)p->new_size, (unsigned long long)ln.max_end,\n"
    "            (unsigned long long)p->content_epoch, (unsigned long long)ln.fenced_epoch, (unsigned long long)p->candidate_gen);\n")
rep('src/meta/meta_apply/append.c', "    out->offset = max_u64(phys, cur.watermark);\n",
    "    out->offset = max_u64(phys, cur.watermark);\n"
    "    fprintf(stderr, \"K388 rsv ino=%llu off=%llu len=%llu phys=%llu watermark=%llu nopen=%u base=%llu lanes=%llx\\n\",\n"
    "            (unsigned long long)ino, (unsigned long long)out->offset, (unsigned long long)len, (unsigned long long)phys,\n"
    "            (unsigned long long)cur.watermark, cur.nopen, (unsigned long long)row.base_size, (unsigned long long)row.active_lanes);\n")
p = 'src/client/efs_fuse/write.c'
t = open(p).read()
i = t.index('int efs_fuse_write_buf(')
a = '    int rc = efs_rc_to_errno(efs_delegation_enter(fi, &use));\n'
j = t.index(a, i) + len(a)
t = t[:j] + '    fprintf(stderr, "K388 req off=%lld len=%zu shared=%d\\n", (long long)offset, buf ? fuse_buf_size(buf) : 0, use.shared);\n' + t[j:]
open(p, 'w').write(t)
