/* K393 why: the per-reason totals of degraded acknowledgements print once at unmount, with
 * the away path (-2 unreachable, -1 no-spare) named apart. failed==4 is no path's value, so it
 * keeps the out-of-range name "none". The unit drives the counting and naming functions that
 * write.c calls (degraded_record counts, degraded_why names); it does not run degraded_record
 * itself, which needs the whole client. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/client/degraded_reason.c"

int main(void)
{
    assert(strcmp(efs_degraded_reason(-2), "unreachable") == 0 && "no re-place tried: a spare may exist");
    assert(strcmp(efs_degraded_reason(-1), "no-spare") == 0 && "re-place found no spare");
    assert(strcmp(efs_degraded_reason(0), "none") == 0);
    assert(strcmp(efs_degraded_reason(1), "hard") == 0);
    assert(strcmp(efs_degraded_reason(2), "budget") == 0);
    assert(strcmp(efs_degraded_reason(3), "busy") == 0);
    assert(strcmp(efs_degraded_reason(4), "none") == 0 && "no path produces 4: no name of its own");
    assert(strcmp(efs_degraded_reason(5), "none") == 0 && "out of range keeps the old fallback");
    assert(strcmp(efs_degraded_reason(-3), "none") == 0);
    fprintf(stderr, "K393 why: failed==4 -> %s, failed==5 -> %s\n", efs_degraded_reason(4), efs_degraded_reason(5));

    efs_degraded_count(4); efs_degraded_count(4); efs_degraded_count(4);
    efs_degraded_count(2);
    efs_degraded_count(-1); efs_degraded_count(-1);
    efs_degraded_count(-2);
    efs_degraded_count(9);

    FILE *f = tmpfile();
    assert(f);
    efs_degraded_totals_report(f);
    long once = ftell(f);
    efs_degraded_totals_report(f);
    assert(ftell(f) == once && "the totals print once");
    rewind(f);
    char line[256] = "";
    assert(fgets(line, sizeof(line), f));
    fprintf(stderr, "%s", line);
    assert(strcmp(line, "efs: degraded acknowledgements at unmount: unreachable=1 no-spare=2 "
                        "none=4 hard=0 budget=1 busy=0\n") == 0);
    fclose(f);
    puts("K393 why: unreachable and no-spare are named apart, the totals print once at unmount PASS");
    return 0;
}
