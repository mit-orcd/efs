#!/bin/sh
# strace-fuse.sh ENDPOINT MOUNTPOINT -f: K144_PROBE_FUSE for e3_capture.py: ./efs-fuse under strace, every FUSE request
# read and reply written and every socket byte count, with the first 64 bytes of each buffer, to MOUNTPOINT.strace.
exec strace -f -tt -T -qq -x -s 64 -o "$2.strace" \
    -e trace=read,readv,write,writev,recvfrom,recvmsg,sendto,sendmsg,connect,accept4,close,shutdown \
    "$PWD/efs-fuse" "$@"
