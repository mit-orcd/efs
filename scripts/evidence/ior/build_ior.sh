#!/bin/bash
# Build ior 4.0.0 as the current user under $HOME/efs-tools (nothing system-wide) with the
# MPICH of ~/anaconda3 (the home directory is shared by node9900 and fstor007).
# usage: build_ior.sh TARBALL EXPECTED_SHA256   (the release page publishes no checksum: pass the sha256 recorded
# on docs/status/2026-11/ior-scaling-baseline-20261124.md, taken from the tarball downloaded over TLS)
# The tarball is ior-4.0.0.tar.gz from https://github.com/hpc/ior/releases/tag/4.0.0 (363141 bytes).
# For another MPI set both IOR_PREFIX and IOR_MPICC, and source its mpivars.sh first if it has one. For Hh/Hi
# (ior_hard.py drives OpenMPI): IOR_PREFIX=$HOME/efs-tools/ior-4.0.0-ompi, IOR_MPICC=/usr/mpi/gcc/openmpi-*/bin/mpicc.
set -euo pipefail
tar_=$1; want=$2
got=$(sha256sum "$tar_" | cut -d' ' -f1)
echo "tarball sha256: got=$got want=$want"
[ "$got" = "$want" ] || { echo "sha256 mismatch: not building" >&2; exit 1; }
P=${IOR_PREFIX:-$HOME/efs-tools/ior-4.0.0}; mkdir -p "$HOME/efs-tools"
M=${IOR_MPICC:-$HOME/anaconda3/bin/mpicc}
B=$(mktemp -d "${TMPDIR:-/tmp}/efs-p1-iorbuild.XXXXXX")   # a fresh directory: nothing is removed before the build
tar -xzf "$tar_" -C "$B"
export PATH=${M%/*}:$PATH MPICH_CC=gcc OMPI_CC=gcc
cd "$B/ior-4.0.0"
./configure --prefix="$P" CC="$M" >configure.log 2>&1 || { tail -30 configure.log; exit 1; }
make -j8 >make.log 2>&1 || { tail -30 make.log; exit 1; }
make install >/dev/null
# ior -h exits 1 after printing its synopsis
if [ -x "${M%/*}/mpichversion" ]; then mpi=$("${M%/*}/mpichversion" | sed -n 1p); else mpi=$("$M" --showme:version 2>&1 | sed -n 1p); fi
{ gcc --version | head -1; echo "$mpi"; { "$P/bin/ior" -h 2>&1 || true; } | sed -n 1p; sha256sum "$P/bin/ior"; } | tee "$P/BUILD-INFO.txt"
~/bin/edelete --force --delete "$B"
