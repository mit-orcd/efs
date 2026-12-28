# the two later series, one after the other, once the first has ended
until grep -q '^DONE' /data1/07/k401t2/out; do sleep 60; done
R=/data1/07/k401t3 bash /data1/07/k401t3/r.sh tcp shuf1 seq128k1
R=/data1/07/k401t4 bash /data1/07/k401t4/r.sh rdma all
