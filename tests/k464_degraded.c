/* K464. The actual fsync sweep writes one repair mark. The mount total
 * must show it exactly once even after a second fsync. make red-k464 */
#define main data_commit_main
#include "test_data_commit.c"
#undef main
#include "../src/client/degraded_reason.h"

int main(void)
{
    for (int i = 1; i <= 3; i++) epochs[i] = 101;
    assert(put(4640, 0, 1, 2, 3, 7) == EFS_OK);
    down[3] = 1;
    reset();
    assert(efs_client_data_commit(4640) == EFS_OK);
    assert(marks == 1 && mark_fi == 2 && mark_node == 3 && !live());
    assert(efs_client_data_commit(4640) == EFS_OK && marks == 1);

    FILE *f = tmpfile();
    assert(f);
    efs_degraded_totals_report(f);
    rewind(f);
    char line[512];
    assert(fgets(line, sizeof(line), f) && strchr(line, '\n'));
    assert(fclose(f) == 0);
    unsigned long long total = 0;
    for (char *p = line; (p = strchr(p, '=')); ) {
        char *end;
        ++p;
        total += strtoull(p, &end, 10);
        assert(end > p);
        p = end;
    }
    printf("%sK464 fsync=0 marks=%d total=%llu expected=1\n", line, marks, total);
    return total != 1;
}
