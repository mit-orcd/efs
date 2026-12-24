# private print (fix tree only): reads whose fetch was lost to a replaced object or an open upload window
p = 'src/client/read.c'
s = open(p).read()
a = '        return 0;\n    const uint64_t now = efs_wait_now_ms();\n'
assert s.count(a) == 1
s = s.replace(a, '        return 0;\n    { static unsigned long long n; unsigned long long k = __atomic_add_fetch(&n, 1, __ATOMIC_RELAXED);\n'
              '      fprintf(stderr, "k473-reached n=%llu ci=%u moved=%d open=%d\\n", k, ci, moved, open); }\n'
              '    const uint64_t now = efs_wait_now_ms();\n')
open(p, 'w').write(s)
