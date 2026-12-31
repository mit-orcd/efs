#!/bin/bash
set -e

usage() {
    cat <<EOF
Usage:
  $0 [--perf] <addr:port> <path[,path...][:quota]> [join-addr:port|join] [extra-efsd-args...]
  $0 init <addr:port> <path[,path...][:quota]> [extra-efsd-args...]
  $0 <addr:port> <control-dir> [join-addr:port|join] --metadata-only
  $0 stop <path[:quota]|path[,path...]|addr:port>

  init:   once per cluster, on the first node's empty storage (efsd --init-cluster).
          start never does this: empty storage there may be a drive that did not mount.
  start:  bind addr:port; one storage path or comma-separated 1..24 paths
          (optional :quota after the path list). Without a join target the
          storage must already name a member (after init, or a restart); with join-addr:port it joins through that
          member, with the word "join" through discovery on the local
          subnet (efsd --join [SEED] --listen ADDR:PORT STORAGE). Node ids
          come from the cluster.
  --perf: record efsd (perf record -F 499 -g) until stop.
          stop then writes flat.txt, by_thread.txt, and callers.txt under
          ~/orcd/scratch/efs/perf/efsd-<port>/ (override with EFS_PERF_DIR).
  stop:   stop by first storage path (PID file) or by addr:port
  env:    EFS_TRANSPORT=auto|tcp|rdma (default auto: RDMA if IB is up, else TCP)
          rdma is strict (no TCP fallback). Optional EFS_RDMA_DEV=<ibdev>.
EOF
    exit 1
}

# Mark files start writes so stop can find the perf directory.
perf_mark_storage() {
    local storage=$1
    storage=${storage%%,*}
    echo "$storage/log/efsd.perfdir"
}

perf_mark_port() {
    local root=${EFS_PERF_DIR:-$HOME/orcd/scratch/efs/perf}
    echo "$root/.port-$1"
}

finish_perf_dir() {
    local dir=$1 ppid i
    [ -n "$dir" ] && [ -d "$dir" ] || return 0
    python3 ./scripts/server_processes.py stop-perf "$dir/perf.pid" "$dir/efsd.data" || return 1
    if [ ! -s "$dir/efsd.data" ]; then
        echo "ERROR: no perf data at $dir/efsd.data (see $dir/perf.stderr)" >&2
        return 1
    fi
    echo "Writing perf reports in $dir"
    (
        cd "$dir"
        perf report -i efsd.data --stdio --no-children --sort dso,sym --percent-limit 0.3 -g none > flat.txt
        perf report -i efsd.data --stdio --no-children --sort comm,sym --percent-limit 0.5 -g none > by_thread.txt
        perf report -i efsd.data --stdio --children --sort sym --percent-limit 2 -g caller,0.5,callee,function,percent > callers.txt
    )
    echo "perf reports: $dir/flat.txt $dir/by_thread.txt $dir/callers.txt"
}

finish_perf_mark() {
    local mark=$1 dir
    [ -f "$mark" ] || return 0
    dir=$(cat "$mark")
    rm -f "$mark"
    finish_perf_dir "$dir"
}

start_server_perf() {
    local pid=$1 port=$2 storage=$3
    local root dir
    root=${EFS_PERF_DIR:-$HOME/orcd/scratch/efs/perf}
    dir="$root/efsd-$port"
    command -v perf >/dev/null 2>&1 || { echo "ERROR: perf not on PATH" >&2; return 1; }
    mkdir -p "$dir" "$storage/log"
    rm -f "$dir/efsd.data" "$dir/flat.txt" "$dir/by_thread.txt" "$dir/callers.txt"
    # nohup keeps $! as perf. setsid's parent is not the recorder, so
    # stop would fail to flush efsd.data.
    nohup perf record -F 499 -g -p "$pid" -o "$dir/efsd.data" \
        </dev/null >"$dir/perf.stdout" 2>"$dir/perf.stderr" &
    echo $! > "$dir/perf.pid"
    python3 ./scripts/server_processes.py record-perf "$dir/perf.pid" "$dir/efsd.data" || return 1
    echo "$dir" > "$(perf_mark_storage "$storage")"
    echo "$dir" > "$(perf_mark_port "$port")"
    echo "perf record -F 499 -g -p $pid -> $dir/efsd.data"
}

# Run from the project root so efsd is found.
cd "$(dirname "$0")/.."

# Exit status: 0 for no daemon or an orderly stop; 3 forced (stores
# preserved); 4 barrier failed or outcome unknown. See server_processes.py.
kill_from_pidfile() {
    local file=$1 storage=$2
    python3 ./scripts/server_processes.py stop-file "$file" "$storage"
}

kill_port_holder() {
    local port=$1
    local pids=""
    if command -v lsof >/dev/null 2>&1; then
        pids=$(lsof -ti TCP:"$port" 2>/dev/null || true)
    elif command -v fuser >/dev/null 2>&1; then
        pids=$(fuser "$port"/tcp 2>/dev/null || true)
    fi
    if [ -z "$pids" ]; then
        return 0
    fi
    local rc=0 r
    for pid in $pids; do
        if [ -r "/proc/$pid/cmdline" ] && tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q "efsd"; then
            r=0
            python3 ./scripts/server_processes.py stop-port "$pid" "$port" || r=$?
            [ "$rc" -ne 0 ] || rc=$r
        fi
    done
    return "$rc"
}

cmd_stop() {
    if [ $# -lt 1 ]; then
        echo "Usage: $0 stop <path[:quota]|addr:port>" >&2
        exit 1
    fi
    local target=$1
    # addr:port → kill by port
    if [[ "$target" == *:* ]] && [[ "$target" != /* ]] && [[ "$target" != ./* ]]; then
        local port=${target##*:}
        if [[ "$port" =~ ^[0-9]+$ ]]; then
    local rc=0
    kill_port_holder "$port" || rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "Stopped efsd on port $port (if any)"
    else
        echo "efsd on port $port stopped without an orderly shutdown (rc $rc); stores preserved" >&2
    fi
    finish_perf_mark "$(perf_mark_port "$port")" || echo "WARNING: perf reports were not written" >&2
    return "$rc"
        fi
    fi
    local storage=${target%:*}
    # Multi-path: PID lives under the first root.
    storage=${storage%%,*}
    local rc=0 r=0
    kill_from_pidfile "$storage/log/efsd.pid" "$storage" || rc=$?
    kill_from_pidfile "$storage/efsd.pid" "$storage" || r=$?
    [ "$rc" -ne 0 ] || rc=$r
    if [ "$rc" -eq 0 ]; then
        echo "Stopped efsd for storage $storage (if any)"
    else
        echo "efsd for storage $storage stopped without an orderly shutdown (rc $rc); stores preserved" >&2
    fi
    finish_perf_mark "$(perf_mark_storage "$storage")" || echo "WARNING: perf reports were not written" >&2
    return "$rc"
}

if [ $# -lt 1 ]; then
    usage
fi

PERF=0
if [ "$1" = "--perf" ]; then
    PERF=1
    shift
fi

if [ "$1" = "stop" ]; then
    shift
    stop_rc=0
    cmd_stop "$@" || stop_rc=$?
    exit "$stop_rc"
fi

# Refuse incompatible arguments before creating control paths or stopping a member.
metadata_args() {
    local path=$1 arg
    shift
    [ "$PERF" = 0 ] || { echo "--metadata-only refuses --perf" >&2; return 1; }
    case "$path" in
        *,*) echo "--metadata-only takes one directory, no comma list" >&2; return 1 ;;
        *:*) echo "--metadata-only refuses :quota" >&2; return 1 ;;
        "") echo "--metadata-only needs a control directory" >&2; return 1 ;;
    esac
    for arg in "$@"; do
        case "$arg" in
            --perf|--strace|--writers|--quota|--meta-storage)
                echo "--metadata-only refuses $arg" >&2; return 1 ;;
        esac
    done
}

if [ "$1" = "init" ]; then
    shift
    [ $# -ge 2 ] || usage
    ADDR_PORT=$1
    STORAGE=$2
    shift 2
    if [[ " $* " == *" --metadata-only "* ]]; then metadata_args "$STORAGE" "$@"; fi
    [[ "$STORAGE" =~ ^(.*):([0-9]+([TtGgMmKk][Ii]?[Bb]?)?)$ ]] && STORAGE=${BASH_REMATCH[1]}
    exec ./efsd --init-cluster "$ADDR_PORT" "$STORAGE" "$@"
fi

if [ $# -lt 2 ]; then
    usage
fi

ADDR_PORT=$1
PATH_QUOTA=$2
shift 2

# Optional third positional argument is the join address, or "join"
# (discovery on the local subnet).
JOIN=""
EXTRA_ARGS=()
if [ $# -gt 0 ] && { [[ "$1" == *:* ]] || [ "$1" = join ]; }; then
    JOIN=$1
    shift
fi
for a in "$@"; do
    if [ "$a" = "--perf" ]; then
        PERF=1
    else
        EXTRA_ARGS+=("$a")
    fi
done

METADATA=0
if [[ " ${EXTRA_ARGS[*]} " == *" --metadata-only "* ]]; then
    METADATA=1
    metadata_args "$PATH_QUOTA" "${EXTRA_ARGS[@]}"
fi

ADDR=${ADDR_PORT%:*}
PORT=${ADDR_PORT##*:}

# path[,path...]:quota  — quota is after the last colon only when it looks like
# a size (digits + optional T/G/M/K). Otherwise the whole string is storage.
STORAGE=$PATH_QUOTA
QUOTA=""
if [[ "$PATH_QUOTA" =~ ^(.*):([0-9]+([TtGgMmKk][Ii]?[Bb]?)?)$ ]]; then
    STORAGE=${BASH_REMATCH[1]}
    QUOTA=${BASH_REMATCH[2]}
fi

# K498: a store that names no member is left untouched (log/ or a pid file there would make a later
# `init` refuse it): efsd says why in the foreground. Not with --meta-storage, where the identity is elsewhere.
if [ -z "$JOIN" ] && [ ! -e "${STORAGE%%,*}/mdraft/identity.bin" ] && [[ " ${EXTRA_ARGS[*]} " != *" --meta-storage "* ]]; then
    exec ./efsd "$ADDR_PORT" "$STORAGE" "${EXTRA_ARGS[@]}"
fi

# Create every local root; PID/log live under the first path.
FIRST_STORAGE=${STORAGE%%,*}
IFS=',' read -r -a STORAGE_PATHS <<< "$STORAGE"
for p in "${STORAGE_PATHS[@]}"; do
    mkdir -p "$p" "$p/log"
done

# New PID file location and legacy location at the storage root.
PID_FILE="$FIRST_STORAGE/log/efsd.pid"
# A previous daemon that did not stop orderly fails this start: its
# stores are preserved and a rerun starts on them, never reported as an
# orderly restart.
prev_rc=0
kill_from_pidfile "$PID_FILE" "$FIRST_STORAGE" || prev_rc=$?
[ "$prev_rc" -ne 0 ] || { kill_from_pidfile "$FIRST_STORAGE/efsd.pid" "$FIRST_STORAGE" || prev_rc=$?; }
[ "$prev_rc" -ne 0 ] || [ "$METADATA" = 1 ] || { kill_port_holder "$PORT" || prev_rc=$?; }
if [ "$prev_rc" -ne 0 ]; then
    echo "ERROR: the previous efsd for $FIRST_STORAGE did not stop orderly (rc $prev_rc); stores preserved, nothing started; rerun to start on them" >&2
    exit "$prev_rc"
fi

# K33: no node id; a joiner names its own endpoint with --listen.
if [ -n "$JOIN" ]; then
    ARGS=(./efsd --join)
    [ "$JOIN" = join ] || ARGS+=("$JOIN")
    ARGS+=(--listen "$ADDR_PORT" "$STORAGE")
else
    ARGS=(./efsd "$ADDR_PORT" "$STORAGE")
fi
if [ -n "$QUOTA" ]; then
    ARGS+=(--quota "$QUOTA")
fi
if [ ${#EXTRA_ARGS[@]} -gt 0 ]; then
    ARGS+=("${EXTRA_ARGS[@]}")
fi

LOG_FILE="$FIRST_STORAGE/log/efsd.log"
# Mark where this start's log begins so we can surface join/bind errors.
LOG_MARK=0
if [ -f "$LOG_FILE" ]; then LOG_MARK=$(wc -l < "$LOG_FILE"); fi

# K630: ignore SIGHUP, or the daemon dies with a terminal whose first program this script was (screen -dm, ssh -t).
# nohup execs efsd, so $! stays its PID.
nohup "${ARGS[@]}" >> "$LOG_FILE" 2>&1 < /dev/null &
NEW_PID=$!
echo "$NEW_PID" > "$PID_FILE"
python3 ./scripts/server_processes.py record "$PID_FILE" "$FIRST_STORAGE" || {
    echo "ERROR: efsd did not stay up. Last log lines:"; tail -n 20 "$LOG_FILE"; exit 1; }

echo "efsd started (PID $NEW_PID); logs: $LOG_FILE"
echo "Stop with: $0 stop $FIRST_STORAGE   # or: $0 stop $ADDR_PORT"

# Give efsd a moment to bind and report any immediate failure.
sleep 1
if ! kill -0 "$NEW_PID" 2>/dev/null; then
    echo "ERROR: efsd exited immediately. Last log lines:"
    tail -n 20 "$LOG_FILE" 2>/dev/null || true
    exit 1
fi

if [ "$PERF" = 1 ]; then
    start_server_perf "$NEW_PID" "$PORT" "$FIRST_STORAGE"
fi

# Join failures are non-fatal (efsd runs standalone and retries), but they
# must be visible on the terminal — not only buried in the log.
if [ -n "$JOIN" ]; then
    NEW_LOG=$(tail -n +"$((LOG_MARK + 1))" "$LOG_FILE" 2>/dev/null || true)
    JOIN_ERRORS='Cannot connect to peer|Could not reach|does not answer|no EFS cluster answered|Join refused|Join failed|No HELLO_ACK'
    if echo "$NEW_LOG" | grep -qE "$JOIN_ERRORS"; then
        echo "WARNING: join to $JOIN has not succeeded yet; efsd keeps retrying in the background." >&2
        echo "$NEW_LOG" | grep -E "$JOIN_ERRORS" >&2 || true
        echo "See full log: $LOG_FILE" >&2
    elif ! echo "$NEW_LOG" | grep -q 'Joined cluster'; then
        echo "WARNING: join to $JOIN was requested but no join success was logged yet; check $LOG_FILE" >&2
    fi
fi
