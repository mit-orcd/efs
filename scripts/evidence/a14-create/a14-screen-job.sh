#!/usr/bin/env bash
# Run: bash scripts/evidence/a14-create/a14-screen-job.sh SCREEN_NAME LOG_BASENAME COMMAND [ARGS...]. Page: docs/status/2026-12/a14-lock-physical-empty-create-baseline.md.
set -eu
name=$1
base=$2
shift 2
test "$#" -gt 0
test ! -e "$base.log"
test ! -e "$base.rc"
screen -dmS "$name" bash -c '
  set -o noclobber
  base=$1
  shift
  exec > "$base.log" 2>&1
  printf "command"
  printf " %q" "$@"
  printf "\n"
  "$@"
  status=$?
  printf "%s\n" "$status" > "$base.rc"
  exit "$status"
' bash "$base" "$@"
