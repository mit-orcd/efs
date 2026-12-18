#!/usr/bin/env bash
# Run from the -a11client-wrap git-archive source tree on fcstor003.
set -euo pipefail
fuse=$HOME/efs/libfuse/3.18.3
export PKG_CONFIG_PATH="$fuse/lib64/pkgconfig:$fuse/lib/pkgconfig"
gcc -O3 -g -Wall -Wextra -Werror -Iinclude $(pkg-config --cflags fuse3)     -c a11_client_wrap.c -o a11_client_wrap.o
symbols=(
    ll_read ll_write_run ll_write_buf_run ll_fsync_run
    fuse_reply_buf fuse_reply_iov fuse_reply_write fuse_reply_err
    efs_encode_chunk efs_decode_chunk efs_sum
    efs_conn_send_msg efs_conn_send_msg_parts efs_conn_recv_msg
    efs_conn_recv_msg_into efs_conn_recv_put_reply poll
    efs_client_rpc_getattr efs_client_rpc_getchunks_fileid efs_client_rpc_report_dirty_pub
    efs_append_flush_report efs_client_data_commit
)
flags=(-lpthread -lm -ldl -libverbs "$PWD/a11_client_wrap.o")
for symbol in "${symbols[@]}"; do flags+=("-Wl,--wrap=$symbol"); done
make -j24 EFS_FUSE_PREFIX="$fuse" LDFLAGS="${flags[*]}" efs-fuse
nm efs-fuse | grep ' __wrap_'
