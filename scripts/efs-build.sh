#!/bin/sh
# Put the binaries of a commit on test hosts: build once per group, copy to the
# rest, skip a host that already has them. Run on the Mac, from the repository.
# Page: docs/how-it-works/build-on-hosts.md. Hosts: scripts/build-groups.tsv.
#
#   scripts/efs-build.sh [--jobs N] [--dry-run] <commit> <host>...
#   scripts/efs-build.sh --suffix <tag> [--jobs N] [--dry-run] <tree> <host>...
#
# Check the hosts and the group's build host out of the tracker first and give
# your session id in EFS_SESSION_ID: a host held by another session is refused.
# --no-tracker skips that check; --fetch-libfuse builds libfuse in the tree
# when the pinned one is not deployed on the build host.
set -eu

die() { echo "efs-build: $*" >&2; exit 2; }
usage() { sed -n '6,7s/^# *//p' "$0" >&2; exit 2; }

BINS="efsd efs-fuse efs-mgmt efs-bench"
here=$(cd "$(dirname "$0")" && pwd)
table=$here/build-groups.tsv
suffix= jobs= dry= notracker= fetch=
while [ $# -gt 0 ]; do
    case $1 in
        --suffix) [ $# -ge 2 ] || usage; suffix=$2; shift 2 ;;
        --jobs) [ $# -ge 2 ] || usage; jobs=$2; shift 2 ;;
        --dry-run) dry=1; shift ;;
        --no-tracker) notracker=1; shift ;;
        --fetch-libfuse) fetch=1; shift ;;
        -*) usage ;;
        *) break ;;
    esac
done
[ $# -ge 2 ] || usage
what=$1; shift
case $suffix in *[!A-Za-z0-9._-]*) die "--suffix takes letters, digits, . _ -" ;; esac
case $jobs in *[!0-9]*) die "--jobs takes a number" ;; esac

# field <host> <column>
field() { awk -v h="$1" -v c="$2" '$1 == h && !/^#/ { print $c }' "$table"; }
hosts=
for h in "$@"; do
    [ -n "$(field "$h" 1)" ] || die "unknown host $h: add a row to scripts/build-groups.tsv"
    case " $hosts " in *" $h "*) ;; *) hosts="$hosts $h" ;; esac
done

# The source: a commit, or with --suffix a tree and its uncommitted changes.
if [ -n "$suffix" ]; then
    [ -d "$what" ] || die "--suffix takes a source tree, not $what"
    repo=$what
    [ -z "$(git -C "$repo" ls-files --others --exclude-standard)" ] ||
        die "$repo has untracked files, which would be left out: git add or remove them"
    commit=$(git -C "$repo" rev-parse HEAD)
    object=$(git -C "$repo" stash create)   # makes a commit object, touches no stash
    object=${object:-$commit}
    id=$(printf %.12s "$commit")-$suffix
else
    repo=$here/..
    [ ! -d "$what" ] || die "a tree needs --suffix <tag>; without it give a commit"
    commit=$(git -C "$repo" rev-parse --verify -q "$what^{commit}") || die "no such commit: $what"
    object=$commit
    id=$(printf %.12s "$commit")
fi
tree=$(git -C "$repo" rev-parse "$object^{tree}")
describe=$(git -C "$repo" describe --tags --match 'v*' --always "$commit")${suffix:+-$suffix}

builders=
for h in $hosts; do
    b=$(field "$h" 3)
    case " $builders " in *" $b "*) ;; *) builders="$builders $b" ;; esac
done

# Holds: a host held by another session is not touched. Dry runs check only with a session id.
if [ -z "$notracker" ] && { [ -z "$dry" ] || [ -n "${EFS_SESSION_ID:-}" ]; }; then
    [ -n "${EFS_SESSION_ID:-}" ] || die "set EFS_SESSION_ID to your session id (the one you checked the hosts out with)"
    held=$(curl -s -m5 "${EFS_TRACKER:-http://127.0.0.1:8765}/api/held") ||
        die "the tracker does not answer: start it (~/efs-tracker) or give --no-tracker"
    other=$(printf '%s' "$held" | python3 -c 'import json,sys
want=sys.argv[2:]
for r in json.load(sys.stdin):
    if r["host"] in want and r["session_id"] != sys.argv[1]:
        print("%s is held by %s (%s)" % (r["host"], r["title"], r["session_id"]))' "$EFS_SESSION_ID" $hosts $builders) ||
        die "cannot read the tracker's answer"
    [ -z "$other" ] || { echo "$other" >&2; die "refused: hold the hosts first, or wait"; }
fi

if [ -n "$dry" ]; then
    echo "dry run for $id (a host that already has it is skipped)"
    for b in $builders; do
        echo "build on $b (group $(field "$b" 2)): $(field "$b" 5)/$id -> $(field "$b" 6)/$id"
        for h in $hosts; do
            [ "$h" != "$b" ] && [ "$(field "$h" 3)" = "$b" ] || continue
            via="this Mac"
            [ "$(field "$h" 7)" = - ] || [ "$(field "$h" 7)" != "$(field "$b" 7)" ] || via="the shared home"
            echo "copy $b -> $h via $via: $(field "$h" 6)/$id"
        done
    done
    exit 0
fi

orcd=${EFS_ORCD:-$(cd "$repo" && cd "$(git rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts/orcd}

# on <host> <command>: run a command there, stdin passed through.
on() {
    login=$(field "$1" 4)
    case $login in
        orcd) "$orcd" "$1" "$2" ;;
        *) ssh -o BatchMode=yes -o ConnectTimeout=20 "$login" "$2" ;;
    esac
}
# run <host> <script>: braces so nothing in the script can eat the rest of it.
run() {
    case $(field "$1" 4) in
        wsl) printf '{\n%s\nexit\n}\n' "$2" | ssh -T -o BatchMode=yes "$1" ;;
        *) printf '{\n%s\nexit\n}\n' "$2" | on "$1" 'bash -s' ;;
    esac
}
# unpack <host> <dir>: extract the tar.gz on stdin into <dir>, new mtimes.
unpack() {
    case $(field "$1" 4) in
        # shortcut: untried on the windows host, check the first real run there
        wsl) { echo "mkdir -p \"$2\" && base64 -d <<'EOF' | tar -xzmf - -C \"$2\""; base64; echo EOF; } |
                 ssh -T -o BatchMode=yes "$1" ;;
        *) on "$1" "mkdir -p \"$2\" && tar -xzmf - -C \"$2\"" ;;
    esac
}

# Remote functions: what a set of binaries says about itself, minus the host
# name that --version appends at run time.
facts='facts() {
    lib=$(ldd ./efs-fuse | awk "/libfuse3/ { print \$3 }")
    for b in efsd efs-mgmt efs-bench efs-fuse; do
        # The library may differ in path from the builder'"'"'s, but must resolve and not be the system one.
        if [ $b = efs-fuse ]; then case $lib in /usr/*|/lib*|"") lib= ;; esac; fi
        if [ $b = efs-fuse ] && [ ! -e "$lib" ]; then
            echo "REFUSED $(hostname -s): efs-fuse finds no private libfuse here: run scripts/deploy-libfuse.sh on $(hostname -s) (efsd, efs-mgmt, efs-bench are in place)" >&2
            return 1
        fi
        v=$(./$b --version) || { r=$?; echo "REFUSED $(hostname -s): $b --version failed (status $r)" >&2; return 1; }
        printf "%s\n" "$v" | sed "s/ on [^ ]*)\$/)/"
    done
}'

# marker <host>: prints the tree recorded in the host's completion marker.
marker() { run "$1" "sed -n 's/^tree=//p' \"$(field "$1" 6)/$id/BUILD_OK\" 2>/dev/null || true"; }

build() { # <build host>
    b=$1
    src=$(field "$b" 5)/$id bin=$(field "$b" 6)/$id bld=$src
    v=$(git -C "$repo" show "$object:scripts/deps/libfuse.version" 2>/dev/null || echo 3.18.3)
    fuse=$(field "$b" 8)/$v
    if run "$b" "[ -f \"$fuse/lib/pkgconfig/fuse3.pc\" ] || [ -f \"$fuse/lib64/pkgconfig/fuse3.pc\" ]"; then
        prefix="EFS_FUSE_PREFIX=$fuse"
    elif [ -n "$fetch" ]; then prefix=
    else
        echo "$b: REFUSED, libfuse $v is not deployed at $fuse; run scripts/deploy-libfuse.sh on $b, or give --fetch-libfuse" >&2
        return 1
    fi
    echo "$b: sending source to $src"
    git -C "$repo" archive --format=tar.gz "$object" | unpack "$b" "$src"
    echo "$b: building in $bld"
    run "$b" "set -eu
$facts
mkdir -p \"$bld\" \"$bin\"
exec 9>\"$bld.lock\"
flock 9   # another session building the same commit
if [ -f \"$bin/BUILD_OK\" ]; then echo \"$b: built meanwhile\"; exit 0; fi
cd \"$bld\"
t0=\$(date +%s)
if [ -z \"$prefix\" ]; then
    make libfuse LIBFUSE_VERSION=$v </dev/null >libfuse.log 2>&1 || { tail -20 libfuse.log; exit 1; }
fi
t1=\$(date +%s)
make -j${jobs:-\$(nproc)} $prefix EFS_GIT_ID=$id EFS_GIT_DESCRIBE=$describe EFS_GIT_BRANCH=efs-build $BINS </dev/null >build.log 2>&1 ||
    { grep -m5 -B3 'error' build.log || true; tail -15 build.log; exit 1; }
t2=\$(date +%s)
echo \"$b: libfuse \$((t1 - t0)) s, compile \$((t2 - t1)) s\"
cp $BINS \"$bin/\"
cd \"$bin\"
lib=\$(ldd ./efs-fuse | awk '/libfuse3/ { print \$3 }')
{ printf 'commit=%s\ntree=%s\nbuild_host=%s\nlibfuse=%s\n' $commit $tree $b \"\$lib\"; facts; } >BUILD_OK.tmp
mv BUILD_OK.tmp BUILD_OK"
}

copy() { # <build host> <target>
    b=$1 h=$2
    from=$(field "$b" 6)/$id to=$(field "$h" 6)/$id
    share=$(field "$h" 7)
    if [ "$share" != - ] && [ "$share" = "$(field "$b" 7)" ]; then
        stage="\$HOME/efs/bin-stage/$id"
        run "$b" "set -e; [ -f \"$stage/BUILD_OK\" ] && cmp -s \"$stage/BUILD_OK\" \"$from/BUILD_OK\" && exit 0
mkdir -p \"$stage\"; cd \"$from\"; cp $BINS \"$stage/\"; cp BUILD_OK \"$stage/\"" || return 1
        run "$h" "set -e; mkdir -p \"$to/.in\"; cd \"$stage\"; cp $BINS BUILD_OK \"$to/.in/\"" || return 1
    else
        on "$b" "cd \"$from\" && tar -czf - $BINS BUILD_OK" </dev/null | unpack "$h" "$to/.in" || return 1
    fi
    # Marker last, and only after every binary ran here and said what it said there.
    run "$h" "set -eu
$facts
cd \"$to\"
for f in $BINS; do mv -f .in/\$f .; done
mv -f .in/BUILD_OK BUILD_OK.tmp; rmdir .in
facts >facts.tmp
tail -n +5 BUILD_OK.tmp | diff - facts.tmp >&2 || { echo \"REFUSED $h: --version differs from $b (lines above: < build host, > here)\" >&2; exit 1; }
rm facts.tmp; mv BUILD_OK.tmp BUILD_OK"
}

group() { # <build host>: everything asked for in its group
    b=$1 need= rc=0
    for h in $hosts; do
        [ "$(field "$h" 3)" = "$b" ] || continue
        have=$(marker "$h") || { echo "$h: FAILED, cannot reach it" >&2; rc=1; continue; }
        if [ "$have" = "$tree" ]; then echo "$h: already has $id, nothing to do"
        elif [ -n "$have" ]; then echo "$h: REFUSED, $id there was built from other source: use another --suffix" >&2; rc=1
        else need="$need $h"; fi
    done
    [ -n "$need" ] || return $rc
    have=$(marker "$b") || { echo "$b: FAILED, cannot reach the build host" >&2; return 1; }
    if [ -z "$have" ]; then
        # not "build || ...": that would switch set -e off inside it
        build "$b"
        echo "$b: done, $(field "$b" 6)/$id"
    elif [ "$have" != "$tree" ]; then
        echo "$b: REFUSED, $id there was built from other source: use another --suffix" >&2; return 1
    fi
    for h in $need; do
        [ "$h" != "$b" ] || continue
        if copy "$b" "$h"; then echo "$h: done, copied from $b to $(field "$h" 6)/$id"
        else echo "$h: FAILED (see above), no marker written" >&2; rc=1; fi
    done
    return $rc
}

start=$(date +%s)
pids=
for b in $builders; do
    group "$b" &
    pids="$pids $!"
done
rc=0
for p in $pids; do wait "$p" || rc=1; done
echo "efs-build: $id $([ $rc = 0 ] && echo ready || echo NOT ready on every host), $(($(date +%s) - start)) s"
exit $rc
