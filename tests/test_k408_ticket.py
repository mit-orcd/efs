"""K408. Both the ticket sender's linger and the background settlement poll."""
import re
from k408_wait import function, root, run

src = (root / 'src/client/put_ticket_owner.c').read_text()
header = (root / 'src/client/client_internal.h').read_text()
linger = re.search(r'^#define EFS_PUT_ADMIT_LINGER_US .*', header, re.M).group()
period = re.search(r'^#define SETTLE_PERIOD_MS .*', src, re.M).group()
admit = function(src, 'static void admit_send(')
settle = function(src, 'static void *settle_main(')
run(src, linger + '\n' + period + r"""
#define EFS_PUT_TICKET_BATCH_MAX 2
static struct { pthread_cond_t cv; pthread_mutex_t mu; int queued[1]; int collecting[1]; } g_admit, g_settle;
""", function(src, 'static void admit_deadline(') + r"""
static void exercise(void)
{
    struct cohort { int running; } active = {1}, *mine = &active;
    unsigned g = 0;
    expected = 1;
""" + admit[admit.index('struct timespec until;'):admit.index('g_admit.collecting[g] = 0;')] + r"""
    expected = 250;
""" + settle[settle.index('struct timespec ts;'):settle.index('\n        }', settle.index('struct timespec ts;'))] + """
}
""", 2)
