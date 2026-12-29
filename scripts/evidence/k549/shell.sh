# one server host: is efsd started by server.sh still there after its terminal ends?
R=k549-55d4e71a-shell; D=/data1/05/$R; T=$HOME/orcd/scratch/efs/k549-55d4e71a-3e2081f6c1/new
mountpoint -q /data1/05 && test -w /data1/05 && mkdir $D || exit 1
A=$(ip -br -4 addr | awk '$3 ~ /^10\.1\./ {print $3}' | head -1 | cut -d/ -f1):23100
cd $T || exit 1
./scripts/server.sh init $A $D/store | cut -c26-200
for how in exit hangup; do
  screen -dmS $R-$how bash -i; sleep 2
  screen -S $R-$how -X stuff "cd $T && ./scripts/server.sh $A $D/store > $D/$how.out 2>&1\n"
  sleep 8; p=$(cat $D/store/log/efsd.pid); kill -0 $p && echo "$how: pid $p up before"
  if [ $how = exit ]; then screen -S $R-$how -X stuff "exit\n"; else screen -S $R-$how -X quit; fi
  sleep 5; kill -0 $p 2>/dev/null && echo "$how: PASS pid $p still up, terminal gone (screens: $(screen -ls | grep -c $R))" || echo "$how: FAIL pid $p gone"
  ./scripts/server.sh stop $D/store; cat $D/store/log/efsd.exit
done
