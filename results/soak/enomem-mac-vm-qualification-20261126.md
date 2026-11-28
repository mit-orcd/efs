# ENOMEM launcher qualification in a local root-accessible VM

Follow-up: [2026-11-27 root inventory fix and passing rerun](enomem-inventory-fix-20261127.md). The original failure record below is retained.

Date: 2026-11-26. **Hierarchy creation/readback PASS; global inventory FAIL even as
root. Full campaign remains NOTRUN.** This is actual Linux adapter execution, not
a mock or proof of full workload, resource stress, normal unmount or safe cleanup.

The user authorized testing in a VM on the Mac with root access. We created a
private Tart clone `efs-launcher-qual-20261126` from the stopped `efsgw` guest with
`TART_NO_AUTO_PRUNE=1`. No soak data disk was attached and no existing VM was
restarted. The clone has 4 virtual CPUs, 4096 MiB, a copy-on-write 12 GB root disk,
MAC `72:af:40:38:73:18`, IP `192.168.2.15`, Fedora kernel
`6.19.14-108.fc42.aarch64`. Guest hostname remains efsgw. Guest admin UID 1000 has
passwordless sudo; the privileged probe used UID 0. No EFS daemons/mounts were
present or created. K170 and the original soak attribution remain separate.

## Method and exact code

Initial probe: private source `d40b7f01c5e5ec24e1915b4ef38a6c7343e0de7b`.
Diagnostic rerun: `978448477` changes only the retained exception detail in inventory
failure records, not a refusal criterion. Probe and four imported modules were
transferred into a fresh 0700 `/tmp/efs-launcher-vmqual-<nonce>` directory and each
remote SHA256 was compared against the local bytes. Receipts below bind the exact
files, unit commands, nonce and execution identity. No EFS build or binary involved.

Use the committed `scripts/evidence/enomem-admission/qualify_prerequisites.py` and
its five-file transfer/reproduction procedure from
[ORCD qualification](enomem-orcd-qualification-20261126.md). All commands ran over
SSH to the isolated guest; source transfer, unit execution and inspection each had
a 60-second outer bound. Each unit used 3 GiB memory, swap zero, 200% CPU,
1200-second runtime maximum, 45-second stop maximum, KillMode control-group and
Restart=no. No workload retries or deadline extensions.

The earlier proposed runtime `systemctl set-property ... Delegate=...` command
was rejected: `Cannot set property DelegateControllers, or unknown property`.
Preserve this failure; that advice was not a verified configuration method.
The successful setup used this temporary override **inside the isolated idle VM**:

```sh
sudo mkdir -p /run/systemd/system/user@1000.service.d
printf '%s\n' '[Service]' 'Delegate=cpu memory pids' | sudo tee /run/systemd/system/user@1000.service.d/90-efs-qualification.conf
sudo systemctl daemon-reload
sudo systemctl restart user@1000.service
systemctl show user@1000.service -p DelegateControllers
```

Do not transplant the restart to a busy shared ORCD user manager. It affects its
user services. The override is runtime-only and this VM had no other workloads.
Run the ordinary probe with `systemd-run --user`; run the separate privileged
probe with `sudo systemd-run` without `--user`. Both use the exact nonce unit and
probe command from the ORCD procedure. Root is only a qualification observer here;
it is not permission to run the synthetic workload or cleanup as root.

## Observed results

- User and root: real `LinuxCgroup` and `Hierarchy.create/verify` PASS. Aggregate
  cpu.max readback was `200000 100000`, memory.max `3221225472`, swap.max zero;
  hierarchy creation set and verified all role limits and pids.max 512. This is
  configuration/readback evidence, not CPU throttling or OOM stress qualification.
  Top-level pids.max in the JSON is the pre-create observation (4663).
- User: global inventory refused reading `/proc/1/ns/pid` (PermissionError).
- Root: host identity readable, but scanner still returns complete=false and
  closure_proved=false. Recorded reasons include `hidden proc inventory` and
  `reference uses detached/unobserved mount`. No criterion was bypassed. These
  refusals need investigation before any global absence claim or payload deletion.
- Final user probe: exit 1, 33 ms, 26 ms CPU, 7.9 MiB peak; final root probe:
  exit 1, 86 ms, 72 ms CPU, 8.4 MiB peak. Earlier failed runs are retained.
- Both final units: MainPID 0 and empty ControlGroup. Final root state was
  failed/exit-code; final user show returned inactive/success after its earlier
  recorded failed invocation (not a passing probe result). The isolated
  guest was then shut down normally; its disk/evidence retained. Other VMs unchanged.
- Inventory regressions: all ten PASS normally and with `python3 -O`; only error
  reporting changed. Documentation and canonical graph checks recorded externally.

## Remaining gates

Root access solves privilege availability, not scanner correctness/completeness.
The unprivileged driver still needs a separately admitted privileged observation
path. Full-client build/capture, resource stress, partial-launch interruption,
normal unmount, complete host-global reference proof, matching outer retirement
and real privileged synthetic-store cleanup remain NOTRUN. Full launcher is not
qualified, and the soak remains stopped. No shared devel merge or push.

Metadata receipts under this chat's external `work/` directory:

- `vm-prerequisites-initial-receipt-20261126.json`: `c4dc6da6f99d7a1d766bc76df9d189200a1ce73ecb43e6016ef8f025eee02fd7`
- `vm-prerequisites-root-initial-20261126.json`: `ac4d6aaad739c37f5ed86a9ed17cc9786d5ed62226e86dc07a15d4c5d451ac3a`
- `vm-prerequisites-receipt-20261126.json`: `adb3c97b0e8456d199f185c025c904d0375fd664f51446bada93aa68db1cd53f`
- `vm-prerequisites-user-20261126.json`: `057db733483cf0940c505cba791aa876f28197416be3fae60a2505174c58a46a`
- `vm-prerequisites-root-20261126.json`: `f48fab005a5b7412dc5846a862fdd619f96db2b46977016cb0ae6e4dc0ffdf31`
- `vm-prerequisites-user-retirement.txt`: `7d51e01e886e56e37818f978fde5464c205e1085a22b336ed88bd95e0fd584f1`
- `vm-prerequisites-root-retirement.txt`: `24aca2b3d62d52e0dfb09de11aa763483965d79856a530bbbe5e88e7ae123b8c`
- `vm-qualification-final-retirement-20261126.txt`: `5fa90bc868994599693e984fbfdb944136997a05d51143ee293b41034393bf94`
- `vm-delegation-20261126.txt`: `1ff426a7ba05899d535812a7ed6d4dff099be5debfb58dc17405f81bab365690`
- `vm-delegation-dropin-20261126.txt`: `949195f5e9206077a02243fc965d1b2b260e81b0cf6a496663bfb348b357bc3f`
