#!/usr/bin/env python3
# K388: mount-side times of each write request's return, each fsync() and each getattr size.
def rep(p, a, b, after=None):
    t = open(p).read(); i = t.index(after) if after else 0; j = t.index(a, i); assert after or t.count(a) == 1, (p, a)
    open(p, 'w').write(t[:j] + b + t[j + len(a):])
p = 'src/client/efs_fuse/write.c'
rep(p, '        rc = shared_write_finish(ino, fi, offset, buf ? fuse_buf_size(buf) : 0, rc, shared_cookie,\n                                 &failed_shared_report);\n',
    '        rc = shared_write_finish(ino, fi, offset, buf ? fuse_buf_size(buf) : 0, rc, shared_cookie,\n                                 &failed_shared_report);\n'
    '    fprintf(stderr, "K388 done ino=%llu off=%lld rc=%d shared=%d\\n", (unsigned long long)ino, (long long)offset, rc, use.shared);\n',
    after='int efs_fuse_write_buf(')
p = 'src/client/efs_fuse/ll_run.c'
rep(p, '    rc = efs_fuse_fsync_ino(ino, datasync, fi);\n',
    '    fprintf(stderr, "K388 fsync-enter ino=%llu\\n", (unsigned long long)ino);\n'
    '    rc = efs_fuse_fsync_ino(ino, datasync, fi);\n'
    '    fprintf(stderr, "K388 fsync-reply ino=%llu rc=%d\\n", (unsigned long long)ino, rc);\n')
rep(p, '        fuse_reply_attr(req, &st, 0.0);\n',
    '    {\n        fprintf(stderr, "K388 getattr ino=%llu size=%lld\\n", (unsigned long long)ino, (long long)st.st_size);\n        fuse_reply_attr(req, &st, 0.0);\n    }\n',
    after='void ll_getattr(')
