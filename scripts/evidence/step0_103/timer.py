#!/usr/bin/env python3
"""Make the K644 counting build: time pthread_create and pthread_join inside the fsync() proof of data_commit.c.
usage: timer.py TREE   (a 1.0.2 source tree; its efs-fuse is used for this one count and never for a call time)"""
import sys
p = sys.argv[1] + '/src/client/data_commit.c'
s = open(p).read()


def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


rep('#include <time.h>\n', '#include <time.h>\nstatic __thread long long k644_c, k644_j;\nstatic __thread int k644_n;\n'
    'static long long k644_now(void)\n{\n    struct timespec t;\n    clock_gettime(CLOCK_MONOTONIC, &t);\n'
    '    return t.tv_sec * 1000000000ll + t.tv_nsec;\n}\n')
rep('        started[n] = pthread_create(&th[n], NULL, commit_one, &jobs[n]) == 0;\n',
    '        long long k644_t = k644_now();\n'
    '        started[n] = pthread_create(&th[n], NULL, commit_one, &jobs[n]) == 0;\n'
    '        k644_c += k644_now() - k644_t;\n        k644_n++;\n')
rep('''            for (int i = 0; i < n; i++)
                if (started[i]) pthread_join(th[i], NULL);
''', '''            long long k644_t = k644_now();
            for (int i = 0; i < n; i++)
                if (started[i]) pthread_join(th[i], NULL);
            k644_j += k644_now() - k644_t;
            fprintf(stderr, "K644T n=%d create_ns=%lld join_ns=%lld\\n", k644_n, k644_c, k644_j);
            k644_c = k644_j = k644_n = 0;
''')
open(p, 'w').write(s)
print('patched', p)
