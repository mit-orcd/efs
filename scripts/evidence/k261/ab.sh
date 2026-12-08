# ab.sh: devel and branch members alternated, 3 runs each. ORCD = a helper called as: $ORCD <host> <command>
O=${ORCD:?set ORCD to the ssh helper}
n=0
for pair in 1 2 3; do for side in base head; do
  for p in "fcstor011 65" "fcstor003 57" "fcstor012 66" "fcstor013 67"; do set -- $p; $O $1 "~/k261-ab-20261207/member.sh swap $side 172.16.223.$2" 2>&1 | grep -v cargo | sed "s/^/$1 /" & done; wait
  sleep 8
  $O fstor007 /tmp/k261-ab/pin.sh 2>&1 | grep -v cargo || exit 1
  v=; [ $pair = 3 ] && v=verify
  $O fstor007 "/tmp/k261-ab/run.sh $side$pair $v" 2>&1 | grep -v cargo
  echo "exe: $($O fcstor012 'read -r p r < /tmp/k261-ab.pid; sha256sum /proc/$p/exe | cut -c1-12' 2>&1 | grep -v cargo)"
done; done
