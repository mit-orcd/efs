"""K408. Global drain polls at most 50 ms or the remaining RPC budget."""
from k408_wait import function, root, run

src = (root / 'src/client/efs_fuse/writeback.c').read_text()
run(src, r"""
static struct { pthread_mutex_t mu; pthread_cond_t idle; } g_wb;
static uint64_t budget;
#define efs_client_rpc_deadline_ms() (100 + budget)
#define stats_now_ms() 100
#define efs_client_rpc_past_deadline() 0
enum { EFS_OK, EFS_ERR_IO, EFS_ERR_BUSY };
""", function(src, 'static int wb_wait_idle_budget(') + r"""
static void exercise(void)
{
    budget = 90; expected = 50; assert(wb_wait_idle_budget() == EFS_OK);
    budget = 17; expected = 17; assert(wb_wait_idle_budget() == EFS_OK);
}
""", 2)
