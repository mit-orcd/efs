From Mike and fable, Dec 31, 2026, for Astra agent 2. This text REPLACES astra2-meta-three-20261231.md (the
metadata-only series): if you have started that one, stop its members normally, give its holds back, write
one line in its STATUS.md saying where it stopped, and go on here. Mike wants the FULL file system measured
on the new store: normal members that hold metadata and file data, a mount, and the usual data and metadata
performance series through that mount. It comes before package L; do L after it. This is measurement work on
Mike's own file system (EFS) on your own test cluster, as your normal login user. No product change, no
commits, no board messages, no messages to other sessions. After this text you get no further answers; if
your tooling declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on
with the next step. Never more than three things running at once.

THE CODE
Astra's local branch astra/meta-105 at commit d64164fe8b78 (in the repository /Users/mike/git/efs; worktree
/Users/mike/git/efs-wt-astra-meta-105, which belongs to the first Astra agent: read the commit from the
repository, change nothing in that directory). It is devel 7a1711b8fcea (release 1.0.4 plus the new metadata
engine, protocol 33, store version 19) plus five commits of the first agent. Use exactly that commit even if
the branch has moved on; name it in every table heading. Do not switch branches or commit in
/Users/mike/git/efs. Bring the commit to the hosts and build it the way you brought and built the tag for
package F, into new directories whose names start with astra2-f3-. If the build or the first start of the
members does not succeed, write what it printed, mark the rest NOTRUN, and stop.

WHAT TO READ FIRST (only these, at that commit)
- docs/using/benchmarks.md: the efs-bench commands and their limit (keep --size well below 256M).
- scripts/evidence/ior/README.md with build_ior.sh and ior_scaling.py; docs/status/2026-11/ior-scaling-baseline-20261124.md:
  the ior series and its earlier figures.
- docs/status/2026-12/d4-mdtest.md: the mdtest series through one mount, its command line and earlier figures.

HOSTS
Three different ORCD hosts, one normal member on each, and one more host for the mount. Ask the tracker at
127.0.0.1:8765 (session and agent as before, activity `performance`): members on three of fcstor005,
fcstor006, fcstor008, fcstor012; the mount on fcstor003 or fstor007. If the four are not free, ask again
every 10 minutes for up to one hour, then NOTRUN. Do not ask for fcstor004, fcstor009 or fcstor011 (a large
store rests there), nothing on fcstor010, fcstor013 to fcstor015 are out of use. Ports 26300 to 26399.
Stores under /data1/NN/astra2-f3-20261231/, one numbered directory per member, never in /data1 itself and
never in a directory named m1 or m2. The mount under /tmp/efs/mounts/astra2-f3 on fcstor003, or
/data1/efs/mounts/astra2-f3 on fstor007. Quota 64 GiB per member. All processes in screens. Give every hold
back when the series ends. Remove nothing on any host except the test files a series tells you to remove
through the mount; name what you leave in paths.md.

THE CLUSTER
A fresh cluster of three normal members, one store each, formed as you formed the clusters of packages F to
K (there on one host, here on three). One mount over TCP. Keep `efs-mgmt raft-status` of all three members
from before and after each part. Each part runs once; no repeats beyond what its own page prescribes.

PART 1. DATA WITH efs-bench (no mount)
 efs-bench NODE:PORT --size 128M --io-size 4M --workers W --id N      and the same with --read
for W = 1 and 8, a fresh id each.
 | Workers | Write MiB/s | Read MiB/s |

PART 2. DATA THROUGH THE MOUNT WITH ior
As the README prescribes for a cluster of three members: build ior with build_ior.sh if it is not built yet,
then the series of ior_scaling.py for this one cluster size.
 | Case as the README names it | Write MiB/s | Read MiB/s | The Nov 24 page's figure for 3 members |
If ior or mpirun cannot be had with what is on the host and build_ior.sh, the part is NOTRUN; install nothing.

PART 3. METADATA THROUGH THE MOUNT WITH mdtest
The command line of d4-mdtest.md, with 1, 8 and 64 ranks, 64 directories, 0 bytes and 4096 bytes per file,
three repetitions per shape as that page does.
 | Ranks | Bytes per file | Create/s | Stat/s | Read/s | Remove/s | The D4 page's figure for the same shape |
The D4 page had its three members on one host; say so beside the comparison.

PART 4. THE SAME OVER RDMA, ONCE
If the mount host and all three member hosts show the device mlx5_2 (mlx5_0 on fstor007): a second mount
over RDMA, then part 1 with W = 8 and the largest ior case of part 2, one run each.
 | Test | TCP | RDMA |
Otherwise NOTRUN with the host that has no such device.

AT THE END
One line each: whether every run ended with exit status 0 and its own OK line; what else ran on the four
hosts, as the tracker shows it; the store size per member as the member reports it (no directory walks).
Detach the mounts, stop the three members normally, leave the stores in place.

REPORT
Directory review-20261217/out/astra2-full-efs-three-20261231/ with STATUS.md (one line per part),
data.md (parts 1, 2, 4), metadata.md (part 3) and paths.md: the finding first in bold, the table, then method
and the commands as run. Every cell is a figure you measured or NOTRUN with its reason. Report "full EFS
three-member series is complete" with the lines of STATUS.md. Then go on with package L.
