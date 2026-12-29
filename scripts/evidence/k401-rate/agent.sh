#!/bin/bash
# K594 member agent: one per member host, started once from the Mac, in its own screen. It runs only the fixed steps
# below; a step file is read as data (one line, checked against a fixed pattern) and never run as a command.
#
#   agent.sh CTL K IP PORT SEED SLOT_ROOT SLOT RUNNER DEV TREE_A TREE_B TREE_C TREE_D [WATCH_S]
#   WATCH_S: the watchdog limit in seconds (default 900); a test lowers it by this argument, not by an edited copy
#   CTL: the shared control directory; K: this member's index (0 is the cluster's first member); SEED: IP:PORT of member 0
#
# Steps, in CTL/m<K>/step-NNNN (one line each; NNNN counts up from 0001; the orchestrator writes them):
#   start RUN BUILD TRANSPORT   member.sh on this host for RUN, build letter A-D; ack: started PID
#   report RUN                  pid, utime+stime ticks, store df (size, avail), the first transport line; ack: report ...
#   stop RUN                    stop the member by its pid from its run directory; ack: stopped PID | STILL PID | no-pid
#   end                         stop what this agent started and exit
# Answers: CTL/m<K>/ack-NNNN, written as a temp file then renamed. Every ack starts with the step's verb.
# Heartbeat: CTL/hb, written by the orchestrator; if its content does not change for 15 minutes, this agent stops its
# member by pid and exits (nothing else is done while the series is quiet).
set -u
CTL=$1 K=$2 IP=$3 PORT=$4 SEED=$5 SLOT_ROOT=$6 SLOT=$7 RUNNER=$8 DEV=$9
TREE_A=${10} TREE_B=${11} TREE_C=${12} TREE_D=${13} WATCH=${14:-900}
[[ $WATCH =~ ^[0-9]+$ ]] || { echo "STOP bad watchdog limit"; exit 2; }
MY=$CTL/m$K
[[ $K =~ ^[0-9]+$ ]] || { echo "STOP bad index"; exit 2; }
mkdir -p "$MY" || { echo "STOP mkdir $MY"; exit 2; }
ack() { printf '%s\n' "$2" > "$MY/.tmp-ack-$1" && mv -f "$MY/.tmp-ack-$1" "$MY/ack-$1"; }
hb_read() { cat "$CTL/hb" 2>/dev/null; }
hb_last=$(hb_read); hb_t=$(date +%s)
next=1; started_run=""; started_pid=""
treeof() { case $1 in A) echo "$TREE_A";; B) echo "$TREE_B";; C) echo "$TREE_C";; D) echo "$TREE_D";; esac; }
pidf_of() { echo "$SLOT_ROOT/$SLOT/k594-$1-m$K/member.pid"; }
pid_ok() { [[ $1 =~ ^[0-9]+$ ]]; }
ticks() { awk '{print $14+$15}' "/proc/$1/stat" 2>/dev/null; }

while :; do
  n=$(printf 'step-%04d' $next); f=$MY/$n
  if [ -e "$f" ]; then
    line=$(head -c 300 "$f")
    num=$(printf '%04d' $next); verb=${line%% *}
    if [[ $line =~ ^start\ ([A-Za-z0-9._-]{1,80})\ ([ABCD])\ (tcp|rdma)$ ]]; then
      run=${BASH_REMATCH[1]} b=${BASH_REMATCH[2]} tr=${BASH_REMATCH[3]}
      tree=$(treeof "$b"); d=$SLOT_ROOT/$SLOT/k594-$run-m$K
      seedarg=-; [ "$K" = 0 ] || seedarg=$SEED
      if [ -e "$d" ]; then ack "$num" "start refused: exists $d"
      else
        mkdir "$d" && screen -dmS "k594-$run-m$K" bash -c "bash $RUNNER/scripts/evidence/k594/member.sh $tree $IP $PORT $seedarg $run $d/store $tr $DEV $d/member.pid > $d/member.out 2>&1"
        started_run=$run; pf=$(pidf_of "$run"); p=""
        for _ in $(seq 60); do p=$(cat "$pf" 2>/dev/null); pid_ok "$p" && break; sleep 1; done
        if pid_ok "$p"; then started_pid=$p; ack "$num" "started $p"; else ack "$num" "start failed: no pid"; fi
      fi
    elif [[ $line =~ ^report\ ([A-Za-z0-9._-]{1,80})$ ]]; then
      run=${BASH_REMATCH[1]}; d=$SLOT_ROOT/$SLOT/k594-$run-m$K
      p=$(cat "$(pidf_of "$run")" 2>/dev/null); t=$(ticks "$p")
      read -r sz av < <(df -B1 --output=size,avail "$d/store" 2>/dev/null | tail -1)
      tl=$(grep -ai transport "$d/member.out" 2>/dev/null | head -1 | tr -d '\r' | cut -c1-200)
      ack "$num" "report pid=$p ticks=${t:-NA} size=${sz:-NA} avail=${av:-NA} transport=${tl:-none}"
    elif [[ $line =~ ^stop\ ([A-Za-z0-9._-]{1,80})$ ]]; then
      run=${BASH_REMATCH[1]}; p=$(cat "$(pidf_of "$run")" 2>/dev/null)
      if pid_ok "$p"; then kill "$p" 2>/dev/null; sleep 3
        if kill -0 "$p" 2>/dev/null; then ack "$num" "STILL $p"; else ack "$num" "stopped $p"; fi
      else ack "$num" "no-pid"; fi
    elif [ "$line" = end ]; then
      [ -n "$started_run" ] && { p=$(cat "$(pidf_of "$started_run")" 2>/dev/null); pid_ok "$p" && kill "$p" 2>/dev/null; }
      ack "$num" "ended"; exit 0
    else
      ack "$num" "refused: unknown step"
    fi
    next=$((next + 1)); hb_t=$(date +%s); continue
  fi
  # no new step: heartbeat check, then poll again in 5 s
  h=$(hb_read)
  if [ "$h" != "$hb_last" ]; then hb_last=$h; hb_t=$(date +%s); fi
  if [ $(( $(date +%s) - hb_t )) -ge "$WATCH" ]; then
    [ -n "$started_run" ] && { p=$(cat "$(pidf_of "$started_run")" 2>/dev/null); pid_ok "$p" && kill "$p" 2>/dev/null; }
    echo "agent m$K: no orchestrator sign for $WATCH s; stopped its member and ended"
    exit 3
  fi
  sleep 5
done
