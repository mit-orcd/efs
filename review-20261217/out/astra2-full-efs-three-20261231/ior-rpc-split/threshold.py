# Diagnostic branch only. Compare the same binary at three sender policies.
from pathlib import Path
admission=Path('src/client/put_ticket_owner.c')
text=admission.read_text()
old='#define ADMIT_OVERLAP_MIN (EFS_PUT_TICKET_BATCH_MAX / 4u)'
assert text.count(old)==1 and not Path('.git').exists()
text=text.replace(old,'''static unsigned experiment_min = EFS_PUT_TICKET_BATCH_MAX / 4u;
static int experiment_one;
__attribute__((constructor)) static void experiment_init(void)
{
    const char *mode = getenv("EFS_T1_SENDER");
    if (!mode) return;
    if (!strcmp(mode, "one")) experiment_one = 1;
    else if (!strcmp(mode, "full")) experiment_min = EFS_PUT_TICKET_BATCH_MAX;
    else if (!strcmp(mode, "immediate")) experiment_min = 2u;
    else abort();
    fprintf(stderr, "ADMIT_POLICY %s min=%u single=%d\\n", mode, experiment_min, experiment_one);
}
#define ADMIT_OVERLAP_MIN experiment_min''')
old='    if (!g_admit.sending[g]) return 0;'
assert text.count(old)==1
admission.write_text(text.replace(old,old+'\n    if (experiment_one) return -1;'))
