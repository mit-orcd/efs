# private, never committed: the step and errno of a failed declaration
p = 'src/common/protocol.c'
s = open(p).read()
def sub(a, b):
    global s; assert s.count(a) == 1, a; s = s.replace(a, b)
sub("""    if (efs_conn_send_msg(c, EFS_MSG_CLIENT_HELLO, &h, sizeof(h)) ||
        efs_conn_recv_msg(c, &type, &reply, &len)) {
""", """    errno = 0;
    int ks = efs_conn_send_msg(c, EFS_MSG_CLIENT_HELLO, &h, sizeof(h));
    if (ks || efs_conn_recv_msg(c, &type, &reply, &len)) {
        fprintf(stderr, "K395DECL step=%s errno=%d\\n", ks ? "send" : "reply", errno);
""")
sub("""    if (efs_send_msg(fd, EFS_MSG_CLIENT_HELLO, &h, sizeof(h)) ||
        efs_recv_msg(fd, &type, &reply, &len)) {
""", """    errno = 0;
    int ks = efs_send_msg(fd, EFS_MSG_CLIENT_HELLO, &h, sizeof(h));
    if (ks || efs_recv_msg(fd, &type, &reply, &len)) {
        fprintf(stderr, "K395DECL step=%s errno=%d mount\\n", ks ? "send" : "reply", errno);
""")
if '#include <errno.h>' not in s: s = '#include <errno.h>\n' + s
if '#include <stdio.h>' not in s: s = '#include <stdio.h>\n' + s
open(p, 'w').write(s)
