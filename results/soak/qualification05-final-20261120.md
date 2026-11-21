# Qualification05: scoped pressure improvement, remaining timeouts

Exact normal source7b22f996978489038fbda6bbf904a4dadc7846a4 uses inherited
write deadlines for paced pressure retries. Final transactions1423/1423PASS,
allcleaned:efs1 678,efs2 745. No transaction failures or exact retries recorded.
Original full coverage216PASS5FAIL2SKIP/223. Both large truncate cases now PASS;
base deep15s,manyfiles75s,namesdirs15s,concurrentcreates15s,mtime15s still FAIL.
This is one scoped loaded window, not universal pressure resolution or whole
acceptance. Previous revisions' failures remain unchanged.

Environment:3VMs,2groups,4bufferedTCPmounts,8workloadworkers,100deleting/reusing
slots/host,2GiB/member; original disk/memory/90-secondlease guards unchanged.
Fullcoveragejobs1 and original case deadlines. Exact binary hashes/version and
build/test commands are in write-pressure-wait-20261120.md and local build.json.
A bounded512MiB candidatebuild ran during the window; no per-case overlap
attribution is available. Reproduce via scripts/soak/prepare_continuous.py and
start_continuous.py with a fresh identity and the exact normal build.

closure_gate.py revoked admissions; close_continuous.py verified workload and
coverage drain, normal four-mount unmount, all owned exits and process/mount
absence on three hosts. --prune removed owned raw stores/binaries/logs after
CLOSED. Compact final receipts and reproductions retained under
/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-05.
Run06 is a distinct REPORT candidate revision; it does not rewrite this result.
