export TZ=UTC LC_ALL=C
host=$(hostname -s | cut -d- -f1)
case $host in fcstor007) NN=09;; fcstor008|fcstor005) NN=06;; *) exit 1;; esac
mkdir -m 700 "$HOME/orcd/scratch/efs/ior105-drive-$1-$host" && cd "$HOME/orcd/scratch/efs/ior105-drive-$1-$host" || exit 1
cp "$HOME/orcd/scratch/efs/ior105-direct.py" direct.py
date -u >trim.log
systemctl show fstrim.service -p ActiveState -p Result -p ExecMainStartTimestamp -p ExecMainExitTimestamp -p ExecMainStatus >>trim.log
systemctl list-timers --all fstrim.timer --no-pager >>trim.log
grep -qx ActiveState=inactive trim.log && timeout 330 python3 -Bu direct.py "$host" "$NN" >write.log 2>&1
echo $? >write.rc
