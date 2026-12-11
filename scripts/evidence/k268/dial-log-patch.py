# K268 diagnostic instrumentation, applied to a scratch copy only. Run from a tree with the fix: python3 dial-log-patch.py LOGFILE
# Logs every error return of host_reply_wait with its reason, and every dial answered.
import sys
p = 'src/server/raft_host.c'
s = open(p).read()
log = sys.argv[1]
a = s.index('static int host_reply_wait(')
b = s.index('\n}\n', a) + 3
f = s[a:b]
def rep(old, new):
    global f
    assert f.count(old) == 1, old
    f = f.replace(old, new)
rep('        if (fd < 0)\n            return -1;\n', '        if (fd < 0) {\n            K268LOG("broken", port);\n            return -1;\n        }\n')
rep('        if (!left)\n            return -1;\n', '        if (!left) {\n            K268LOG("timeout", port);\n            return -1;\n        }\n')
rep('        if (ready < 0 && errno != EINTR)\n            return -1;\n', '        if (ready < 0 && errno != EINTR) {\n            K268LOG("poll", port);\n            return -1;\n        }\n')
rep('                host_submit_stopped = 1;\n', '                K268LOG("CUT", port);\n                host_submit_stopped = 1;\n')
rep('            efs_conn_destroy(alive);\n', '            K268LOG("dial-answered", port);\n            efs_conn_destroy(alive);\n')
macro = ('#define K268LOG(why, port) do { FILE *L = fopen("%s", "a"); if (L) { fprintf(L, "t=%%ld pid=%%d %%s port=%%u stopping=%%d '
         'io_ms=%%d deadline_ms=%%ld elapsed_ms=%%ld\\n", (long)time(NULL), (int)getpid(), why, (unsigned)(port), server_stop_requested(), io_ms, '
         '(long)efs_net_deadline_ms(), (long)((efs_iostats_now_us() + (uint64_t)(io_ms > 0 ? io_ms : EFS_IO_TIMEOUT_MS) * 1000u - end) / 1000u)); '
         'fclose(L); } } while (0)\n' % log)
open(p, 'w').write(s[:a] + macro + f + s[b:])
