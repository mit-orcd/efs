#!/bin/bash
# After k96-node9900.sh, in the same work directory: the unfixed build at --io-size 64K, K96_ROUNDS rounds (2),
# under the same guard. The Nov 30 run's copy also refused to start a round after 21:22 (archived with its logs).
export K96_W=${K96_W:-/tmp/efs-gate-k96-n9900}; cd $K96_W || exit 2
eval "$(sed -n '/^busy() {/,/^}/p;/^guarded() {/,/^}/p' k96-node9900.sh)"
for i in $(seq ${K96_ROUNDS:-2}); do guarded env K96_IO=64K bash in.sh unfixed 64k-$i; done
echo ROUNDS-DONE
