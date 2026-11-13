/* Exercise the real routine/full snapshot split without an RDMA device. */
#include "../src/server/server_internal.h"
#include "efs/rdma.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <pthread.h>

static unsigned scans;
void efs_rdma_totals(struct efs_rdma_totals *out)
{
    ++scans;
    *out = (struct efs_rdma_totals){7, 11, 13, 17, 19, 23};
}

static void *record(void *arg)
{
    (void)arg;
    for(int i=0;i<1000;i++) efs_iostats_add(EFS_IOSTAT_GET,3,20,i%2);
    return NULL;
}
int main(int argc, char **argv)
{
    if(argc>1) {
        pthread_t workers[4];
        for(int i=0;i<4;i++) assert(!pthread_create(&workers[i],NULL,record,NULL));
        for(int i=0;i<4;i++) pthread_join(workers[i],NULL);
        struct efs_msg_io_stats_reply r; efs_iostats_snapshot(&r);
        int off=!strcmp(argv[1],"off"), counts=!strcmp(argv[1],"counters");
        assert(r.cls[EFS_IOSTAT_GET].ops==(off?0:4000));
        assert(r.cls[EFS_IOSTAT_GET].bytes==(off?0:12000));
        assert(r.cls[EFS_IOSTAT_GET].errors==(off?0:2000));
        assert(r.cls[EFS_IOSTAT_GET].us_sum==(off||counts?0:80000));
        if(off||counts) assert(efs_iostats_measure_us()==0);
        assert(efs_iostats_now_us()>0); /* functional scheduling never disabled */
        return 0;
    }

    struct efs_msg_io_stats_reply r;
    efs_iostats_dump_to(stderr, 0); /* even idle routine diagnostics must not scan */
    assert(scans == 0);
    for (int i = 0; i < EFS_IO_STATS_CLASSES; ++i) {
        efs_iostats_add(i, 100 + i, 20, 0);
        efs_iostats_add(i, 200 + i, 40, 1);
    }
    efs_iostats_dump_to(stderr, 1);
    efs_iostats_dump_to(stderr, 1);
    assert(scans == 0);
    memset(&r, 0xa5, sizeof(r));
    efs_iostats_snapshot(&r);
    assert(scans == 1);
    for (int i = 0; i < EFS_IO_STATS_CLASSES; ++i) {
        assert(r.cls[i].ops == 2 && r.cls[i].bytes == (uint64_t)(300 + 2*i));
        assert(r.cls[i].errors == 1 && r.cls[i].us_sum == 60);
        assert(r.cls[i].us_max == 40 && r.cls[i].p50_us == 40);
    }
    assert(r.rdma.live_conns == 7 && r.rdma.data_frames_tx == 11);
    assert(r.rdma.data_bytes_tx == 13 && r.rdma.data_frames_rx == 17);
    assert(r.rdma.data_bytes_rx == 19 && r.rdma.credit_stalls == 23);
    efs_iostats_dump_to(stderr, 1);
    assert(scans == 1);
    puts("I/O snapshot: routine dumps never aggregate RDMA; management preserves every field PASS");
    return 0;
}
