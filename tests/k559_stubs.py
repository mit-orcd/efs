"""K559's names for harnesses that cut read() code out of read.c and do not test the wait: read_unreached() never
asks again, so each keeps the outcome of one pass. tests/test_k559_read_retry.py runs the real wait."""
STUB = r'''
struct read_miss { int good; efs_node_id_t node[EFS_NUM_FRAGMENTS]; int rc[EFS_NUM_FRAGMENTS]; };
static __thread __attribute__((unused)) struct read_miss t_miss;
static __thread __attribute__((unused)) int t_pool_job;
struct read_wait { uint64_t began, end, cap, prev; unsigned pass; int best; };
static __attribute__((unused)) void read_wait_done(struct read_wait *w) { (void)w; }
static __attribute__((unused)) int read_unreached(struct read_wait *w, int *rc) { (void)w; (void)rc; return 0; }
'''
# For a harness with no clock or call deadline of its own.
NOW = 'uint64_t efs_wait_now_ms(void) { return 0; }\n'
DEADLINE = 'uint64_t efs_client_rpc_deadline_ms(void) { return 0; }\n'
