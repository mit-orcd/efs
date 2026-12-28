# Sourced by job.sh (and by hand after it, with R and step set): mounted write and read back over both transports
# on both builds, the drives compared.
for t in base new; do for tr in rdma tcp; do
  if [ $tr = rdma ]; then dev=mlx5_0; else dev=; fi
  step cell-$t-$tr env EFS_TRANSPORT=$tr ${dev:+EFS_RDMA_DEV=$dev} timeout -s INT -k 60 600 python3 $R/new/scripts/evidence/k598/bytes_cell.py $R/$t
  grep -E '^(READBACK|n[123]:)' $R/cell-$t-$tr.log
  grep '^FRAG' $R/cell-$t-$tr.log > $R/frag-$t-$tr.txt
done; done
for tr in rdma tcp; do echo "frag $tr: $(wc -l < $R/frag-new-$tr.txt) files, $(cmp -s $R/frag-base-$tr.txt $R/frag-new-$tr.txt && echo EQUAL || echo DIFFER) sizes $(cut -d' ' -f3 $R/frag-new-$tr.txt | sort -u | tr '\n' ' ')"; done
