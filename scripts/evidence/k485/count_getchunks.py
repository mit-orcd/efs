# counting lines only, in a copy of the tree: who asks for each GETCHUNKS. argv[1] = tree.
import sys
p = sys.argv[1] + '/src/client/ops.c'
s = open(p).read()
a = '            int grc = efs_client_rpc_getchunks(g_client.export_id, ino, cur,'
assert s.count(a) == 1
s = s.replace(a, """            {
                void *bt[6] = {0};
                Dl_info di = {0};
                int nbt = backtrace(bt, 6);
                dladdr((void *)efs_client_table_lock, &di);
                char line[160];
                int len = snprintf(line, sizeof line, "K485-REQ");
                for (int f = 0; f < nbt; f++)
                    len += snprintf(line + len, sizeof line - len, " %lx", (unsigned long)((char *)bt[f] - (char *)di.dli_fbase));
                fprintf(stderr, "%s\\n", line);
            }
""" + a)
open(p, 'w').write('#ifndef _GNU_SOURCE\n#define _GNU_SOURCE\n#endif\n#include <dlfcn.h>\n#include <execinfo.h>\n' + s)
