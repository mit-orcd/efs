# Securing EFS cluster endpoints

**Technical decision record and implementation plan · F12 / K656**  
**Baseline** `devel` at `80425f3a717afb88b054e5dcd388780111277134` · Current protocol 28 · Proposed protocol 29  
**Status** Proposed design for a coordinated beta build. No change to the running software or repository.

## Decision summary

Keep EFS's single daemon endpoint, automatic node numbering and Raft membership. Require a unique certificate on each side of every connection, starting with the first join. An administrator approves the stores eligible to found the cluster. EFS commits which stores actually belong to it. A server checks the authenticated identity, current membership and requested operation before it takes any action.

The key design choice is to give a founder enough authority to elect the first leader without giving it general filesystem access. A second choice is to persist a one-time readiness record after both metadata groups agree on the initial cluster. These choices let the system restart without a permanent seed, an online certificate authority or a quorum lookup for each I/O.

| Decision | Implementation |
|---|---|
| Who is official? | A credential proves the identity of one store, mount, monitor or operator. A daemon also needs a matching committed membership row for ordinary peer authority. |
| Who approves a new cluster? | An administrator approves the seed and founders together using an off-host issuer. Every private key remains with its owner. Later additions receive a different enrollment permission. |
| What runs on the wire? | OpenSSL 3, TLS 1.3 with mutual authentication, mandatory protocol 29, encrypted TCP only for the first release. No anonymous bootstrap, shared cluster password, plaintext fallback or mixed versions. |
| Where is permission enforced? | Bound connection admission in `efsd.c`, a common per-request policy before dispatch in `handler.c`, and object, session and Raft checks at the owners of that state. |
| What persists? | Keep the current membership row. Add a group 0 completion record and a stable mount principal to session rows. Keep private keys and certificate files outside EFS data stores and replicated logs. |
| What does this cost? | Certificate provisioning, renewal and revocation become operational responsibilities. The first protected build forgoes native RDMA. A fresh cluster and coordinated rebuild are required. |

**Reading guide** · [Formation](#forming-a-new-cluster) · [Credentials](#credentials-and-provisioning) · [Connections](#connection-lifecycle) · [Protocol](#protocol-29) · [Sessions](#sessions-forwarding-and-storage) · [Implementation sequence](#implementation-sequence) · [Test plan](#acceptance-tests) · [All 65 existing request types](#request-policy-appendix)

### What protection this delivers

An unapproved process on the same subnet, a server from another cluster, or a user with a copy of the EFS software has no authority to send filesystem, administration or consensus requests. An approved mount may perform filesystem work. It cannot vote, approve another store or fence another mount. A health monitor cannot read file contents. A valid storage member can vote only as permitted by that group's Raft configuration.

Here, **official means enrolled and currently authorized**. Possession of a valid private key authenticates the enrolled identity. It does not prove that a specific executable is running. The design assumes trusted administrators, the issuing authority, enrolled daemons and the FUSE service enforcing local POSIX checks. A stolen key or compromised trusted process can exercise the corresponding rights until invalidated. Binary attestation, Byzantine consensus, hostile client hosts and link-saturating denial of service need separate controls. For hostile mounts, add server-side user and namespace authorization plus storage-enforced, short-lived permissions for the object, generation, operation and session, including packed reads. See `docs/how-it-works/architecture.md:151–166` and `src/client/efs_fuse/support.c:914–918`.

### Where the design starts

| Current source | Consequence for the implementation |
|---|---|
| `include/efs/protocol.h:500–508`, `src/common/protocol.c:881–932,1033–1098` | The declaration checks protocol and cluster consistency. Its role flags come from the caller. Derive rights from verified credentials. Keep version, build and foreign-cluster checks. |
| `src/server/efsd.c:223–240,756–853,2507–2518`, `src/server/handler.c:119–144,255,397–413` | Both normal and over-cap admission need replacement. The existing member list supports diagnostics. The variable `efs_tls_conn_member` is thread-local accounting state. |
| `include/efs/membership.h:4–45`, `src/server/member_store.h:8–25` | The ordered membership already has a stable cluster ID, node ID, store token and endpoint. Treat all of them as public identifiers. Reuse the existing durable states and boot counter. |
| `src/server/handler.c:257–408,448–459,1700–1727` | One dispatch loop covers both transports. Some messages contain several operations. Permission checks must precede early replies, dispatch and forwarding. |
| `docs/status/decisions.md:1516–1526`, `docs/status/k/K656.md` | D45 and D46 schedule authentication for beta. K656 narrows the member allowance. Enforcing its request list alone cannot authenticate a caller. |

## Forming a new cluster

**Operator workflow.** Approve the first three stores once. After credential installation, use the existing start and join model. No administrator assigns node IDs or chooses a leader. The examples describe the proposed build. The current binaries do not implement the new security options or tools.

| Host | Service address | Initial authorization | Role after formation |
|---|---|---|---|
| A | `10.0.0.11:17432` | Designated seed for this cluster | Member 1 |
| B | `10.0.0.12:17432` | Founder | Member 2 in this example |
| C | `10.0.0.13:17432` | Founder | Member 3 in this example |
| D | `10.0.0.14:17432` | Later addition only | No peer rights until its addition commits |

1. **Initialize A locally.** Extend `efsd --init-cluster` to persist its existing seed identity and generate the store key and a certificate signing request. It prints the public cluster ID, store token, endpoint and request fingerprint, then exits. It neither serves a socket nor creates an issuing key.
2. **Prepare B and C locally.** Add `efsd --prepare-join`. Each store gets its own durable token, key and signing request before any connection. Its EFS member ID remains unassigned. Re-running preparation on an interrupted store resumes the same pending identity. It cannot reset a promised or formed store.
3. **Approve the initial set.** On the administrator's machine, verify the requests and fingerprints against the hosts through the existing trusted provisioning channel. Issue one seed certificate and two founder certificates scoped to A's cluster ID. Return each leaf certificate, issuer chain, current revocation information and expected seed identity. Only these three stores receive founding permission in this example.
4. **Start the daemons.** A starts on its initialized store. B and C contact A and verify the provisioned seed identity. A verifies each caller before recording a candidate. Explicit addresses and disabled UDP discovery are the initial default. No additional format command is needed.
5. **Check progress and mount.** A monitor can inspect status while the cluster is forming. Once ready, give the FUSE service a separate mount credential and several authenticated bootstrap contacts. A mount cannot sign up another mount. Use the existing client startup sequence with the extra readiness check below.

Illustrative commands use placeholders for verified local storage, credential directories and the assigned mount point. Run each host's service under its normal supervisor. The credential installation between preparation and start happens outside the EFS protocol.

```sh
# Proposed local preparation on A, B and C respectively
efsd --security-dir "$A_ID" --init-cluster 10.0.0.11:17432 "$STORE_A"
efsd --security-dir "$B_ID" --prepare-join --listen 10.0.0.12:17432 "$STORE_B"
efsd --security-dir "$C_ID" --prepare-join --listen 10.0.0.13:17432 "$STORE_C"

# After approval and certificate installation, start each on its own host
efsd --security-dir "$A_ID" --discovery-port 0 10.0.0.11:17432 "$STORE_A"
efsd --security-dir "$B_ID" --discovery-port 0 --join 10.0.0.11:17432 --listen 10.0.0.12:17432 "$STORE_B"
efsd --security-dir "$C_ID" --discovery-port 0 --join 10.0.0.11:17432 --listen 10.0.0.13:17432 "$STORE_C"

# Administrative workstation, then the mount host
efs-mgmt status 10.0.0.11:17432 --security-dir "$MONITOR_ID"
efs-mgmt raft-status 10.0.0.11:17432 --security-dir "$MONITOR_ID"
efs-fuse --security-dir "$MOUNT_ID" 10.0.0.11:17432 "$MOUNTPOINT"
```

The current initialization and join paths are in `src/server/efsd.c:1654–1672,1728–1746,1815–1859,1902–1911` and `src/server/cluster.c:202–296`. Retain their storage-root checks and refusal to initialize an existing identity. Keep the trust configuration separate while a joining store's recorded EFS cluster field is still zero. Require an authenticated contact and the expected cluster ID even in this state.

### Authority during formation

| Durable state or milestone | What may run | What moves it forward |
|---|---|---|
| Seed and joining stores | Authenticated declaration, scoped status, availability preflight, join and retry. No application work or Raft at a seed with no proposal. | A accepts only credentials entitled to found this cluster. Two eligible joiners plus A meet the current minimum. A certificate for D cannot fill C's place. |
| Promised | Peers in the same persisted proposal may exchange direct HELLOs, necessary heartbeats and group 0 consensus traffic. | After the current stable-candidate interval, A orders candidates by address and port, assigns IDs and persists one proposal. B and C verify the designated seed and their own exact row, persist the same proposal and announce their assigned IDs. |
| First membership committed | A named founder can receive the matching formation notice. Permit recovery between nodes in different stages of that same formation. | The elected group 0 leader waits for every proposed founder to announce its promise, then commits `MKFS` with the root, cluster ID and revision 1. B or C may lead. |
| Second group initializing | Allow membership learning, group 2 attachment, elections, replication, the initial `SALT` copy, readiness queries and recovery. | Each receiver persists the committed roster. Group 2 applies the matching cluster ID and initial roster. A local `formed` flag can be true during this stage. |
| Ready | Ordinary operations according to role, including new sessions and subsequent additions. | Group 0 commits `FORMATION_COMPLETE`. Reconnect bootstrap channels for normal service. Permanently close the founding path for this cluster. |

For promised peers, compare the full canonical proposal on first authenticated peer binding and verify the peer against its proposed row. A lagging founder can receive the committed record extending its promise. Require direct authenticated confirmation before counting another founder as present. Relayed HELLOs are hints. Existing state transitions are in `src/server/member_store.c:540–609`, `src/server/raft_host.c:17163–17170,17237–17252,17297–17354,17385–17449,17460–17510,17754–17785` and `src/server/cluster.c:423–445`.

### The first-mount decision

Today FUSE can see `kv_has_root` on one server and then install a membership view. A visible root alone does not establish that the second metadata group has finished initialization. Preserve `kv_has_root` as a diagnostic and add an independent readiness result to authenticated status. See `src/client/efs_fuse/main.c:831–841,945–964`.

**Implement a one-time group 0 record.** Its value is a format byte followed by the canonical encoded initial membership, including the cluster ID. Compare against the immutable founding prefix of later revisions. Exclude current count, changing certificates, leader term and retry index from the completion identity. Keep the existing membership encoding. Reserve a new KV kind for completion on `efs_kv_inode_shard(EFS_ROOT_INO)`.

1. The group 0 leader's membership thread drives the existing group 2 `SALT` copy. Require an applied success for the exact initial record. After an ambiguous result, repeat the idempotent copy or verify the value with an authoritative group 2 read. A delivery ACK is insufficient.
2. Propose the completion entry locally on group 0 and wait for the applied verdict. Deny a direct request to propose this command from **every** network caller. Ordinary Raft replication still carries the leader's log entry. Check for missing completion independently on every leader pass. The volatile `mb_g2_copied` count cannot establish completion.
3. Apply deterministically using only group 0 replicated state. Compare the proposed founding record to committed membership, write it in the existing atomic apply batch and publish readiness after success. A matching repeat succeeds. Refuse conflicts. Halt on unrecognized persisted encoding or storage failure according to existing apply rules. No network, clock or certificate lookup occurs in apply.
4. Restore readiness on replay, clean attach, completed snapshot import and KV rebuild. A server without the root replica uses an authenticated group 0 ReadIndex query and caches the immutable matching result. Keep partial imports unready. Invalidate the cache on store or cluster change. Never require another completion commit for later membership revisions.
5. Gate ordinary client work and online additions at dispatch and at internal producers. In group 0 apply, require the completion record for membership extensions. Keep Raft, initial membership learning, recovery and narrowly scoped status available. The gate must permit the work that creates the record.

**Code placement.** Define the command in `include/efs/meta_cmd.h` and the key in `include/efs/kv_key.h` and `src/kv/kv_key.c`. Implement persistence beside `src/meta/meta_apply/init.c:432–478`. Wire group selection and apply beside `src/server/raft_host.c:2015–2038,5547–5552`. Drive retries from `src/server/raft_host.c:17787–17848,17917–17940`. Include snapshot and import checks in `include/efs/kv_snap.h:21–29` and `src/server/raft_host.c:4728–4761,11474–11532`.

### Failure and recovery

| Interruption | Required outcome |
|---|---|
| Preparation stopped between storage and key writes | Reopen the same pending store. Resume only a provably unfinished local operation. If an issued identity has lost its key, require verified reissuance. Never create a new seed on ordinary startup. |
| Only two eligible founders | Wait and report the missing condition. No administrative force option bypasses the minimum. |
| Proposal persisted, one promise missing | Retry the exact proposal. A permanently lost required founder can block formation. Report its identity. Require an explicit administrative recovery decision. Never replace it automatically. |
| Group 0 committed, leader lost before group 2 or completion | Recover the same roster from committed state. An elected leader repeats notices, verifies or repeats the copy and completes once. No new founding approval or second format. |
| Ready cluster restarts without A | Use the persisted record and normal quorum rules. Clients may contact other approved members. No permanent seed role or requirement that every founder return. |


## Credentials and provisioning

### Trust model

Use one dedicated certificate authority per cluster format. A site PKI may provide a dedicated intermediate. For a small installation, ship a separate offline `efs-pki` utility in `tools/efs-pki/` using OpenSSL's certificate APIs. The daemon never signs certificates. The administrator keeps the signing key and issuance ledger off the EFS hosts. A new cluster at the same addresses gets a fresh issuer and cluster identity.

Pin the approved cluster issuer and expected cluster ID through trusted provisioning. Check the exact issuing key as well as the chain when a site root serves several clusters. Never accept the general operating-system CA set or learn trust from a seed's reply. Provision the seed's expected token and address for formation, and multiple trusted contacts for clients. Later addresses may come from an authenticated committed view. Verify each destination independently before using it. [RFC 5280 §6.1.1](https://datatracker.ietf.org/doc/html/rfc5280#section-6.1.1), [RFC 9525 §6.1](https://www.rfc-editor.org/rfc/rfc9525.html#section-6.1)

**Certificate profile.** Use one canonical EFS URI in the subject alternative name. The following patterns are proposed application identities. The address check is separate. Use fixed-width lowercase hexadecimal for the 64-bit cluster and token, a nonzero 128-bit issuer-assigned principal for every non-node identity, and a canonical decimal port. Reject ambiguous identities, unknown roles, unknown grants and duplicate EFS names.

| Certificate | EFS identity in the URI | Additional checks |
|---|---|---|
| Daemon | `efs://<cluster>/node/<token>/<port>/<purpose>` | IP subject alternative name matches the service address. Require server and client authentication purposes. Enrollment purpose is one of `seed`, `founder`, `join` or `member`. |
| Mount | `efs://<cluster>/mount/<principal>` | Client authentication only. One credential per independently trusted mount instance. Restrict to the current single export. |
| Monitor | `efs://<cluster>/monitor/<principal>` | Client authentication only. Permit the bounded health and metrics view. |
| Operator | `efs://<cluster>/operator/<principal>/<grants>` | Client authentication only. Grant a canonical, sorted set drawn from `diagnose`, `form`, `maintenance`, `policy`, `expiry` and `fence`. No implicit peer or mount rights. |

Validate chain, issuer, validity interval, revocation, usage and proof of key possession. For outbound TCP dials, check the expected IP SAN with OpenSSL plus EFS token, cluster and port. On inbound connections compare the certified advertised service address with the approved record. An ephemeral socket source port is never a service identity. Avoid subject common-name matching. [RFC 5280 §4.2.1.12](https://datatracker.ietf.org/doc/html/rfc5280#section-4.2.1.12), [OpenSSL verification parameters](https://docs.openssl.org/3.5/man3/X509_VERIFY_PARAM_set_flags/)

The issuance ledger enforces one seed per cluster and one continuing identity per approved store token. Verify public-key requests against administrative inventory. The signer chooses role, scope and cluster, even if a request supplies its own values. Use the same local key-generation and request workflow for mounts, operators and monitoring services, without creating a storage identity. A service account that operates several mounts needs a separate security directory for each independently trusted instance. Once a matching node is committed, the row supplies its node ID. A matching seed, founder or join certificate then works as an ordinary credential until renewal as `member`. A renewed leaf does not change membership. A wiped store with a new token needs explicit enrollment and cannot take over an occupied ID or address.

### Files and lifecycle

| File under the per-process `--security-dir` | Owner and purpose |
|---|---|
| `identity.key` | Locally generated private key. Service-owned mode 0600 or an equivalent protected key provider. Never include it in EFS logs, snapshots, command arguments or support bundles. |
| `identity.pem` | Current leaf and intermediate chain. Check the key pair and intended local role before opening service. |
| `trust.pem`, `revocations.pem` | Authorized issuer certificates and signed revocation lists. Verify every required issuer, signature, freshness and serial before use. |
| `profile.conf` | Administrator-controlled cluster ID, accepted issuer key identifiers, expected seed and approved first contacts. Reject unknown keys, insecure ownership and conflicting values. |
| `request.pem` | Enrollment output. Contains the public request only. Can be removed after issuance. |

Keep this directory outside EFS stores and mounts. Provision trust files through a protected administrative path. Parse a complete generation and swap it atomically only after validation. The node credential must match the local store token and intended endpoint before serving. A missing key or mismatch stops startup. Never infer a new identity from a failed load. Make `--security-dir` mandatory on network-serving commands and explicit in `scripts/server.sh` and `scripts/client.sh`. Leave local help, version and offline preparation independent of an already-issued certificate.

**Operational starting values.** Node and mount certificates last 30 days with renewal starting 10 days before expiry. Issue operators and monitors for at most 24 hours with automated renewal for monitoring. Publish a signed revocation list daily with a 72-hour maximum validity, refresh local artifacts every minute, and push urgent revocations immediately. These are initial operating choices, with an availability cost for sites using an offline signer. An offline installation needs a scheduled signing and distribution procedure. Operators must be able to repair trust through the out-of-band channel during a cluster outage.

- Keep the last valid generation on a bad reload. Reject older revocation generations. When required revocation information or a credential expires, stop admitting work under it and close corresponding connections, including idle pooled connections. Log and alert ahead of expiry. A partition can delay revocation until the local validity bound. [RFC 5280 §6.3](https://datatracker.ietf.org/doc/html/rfc5280#section-6.3)
- Index active connections by issuer and serial. Revalidate them on generation changes. Invalidate pending work before new effects, drain unaffected connections during planned renewal and keep applying already committed log entries. Revoking a mount credential also calls for the authorized session-fence workflow to release durable resources.
- For issuer rotation, distribute both approved issuers and their revocation data first, reissue credentials, drain old channels, then remove the old issuer. Keep the same cluster ID and principals. Verify quorum before revoking a voting store. Revocation cannot itself remove a Raft member.

### Adding a server after formation

Prepare D locally and approve a `join` certificate for the existing cluster. D can contact any trusted current member and perform the preflight in `src/server/efsd.c:1031–1054`. Verify its identity before `server_member_hello_join` queues work. Carry the approved tuple, leaf identity and issuer/serial through `host_member_add_forward`. The group 0 coordinator revalidates approval and obtains direct proof over a fresh mutual TLS connection to D's certified endpoint before proposing the addition. Permit only this bounded confirmation on D's pre-join listener. Run it outside the membership lock. Tie a callback to an outstanding join and support retry.

**Implementation detail.** The current joining path binds a listener before its join loop completes (`src/server/efsd.c:1132–1208`). Start a bounded confirmation handler on that listener before waiting for admission. Otherwise D could wait for an approval whose callback nobody can answer. D checks the coordinator against a membership view obtained from its provisioned contact. Bind confirmation to a fresh attempt identifier, the intended cluster, token and endpoint. Tear down this handler before transferring listener ownership to normal service. On a lost approval, let the already committed store retrieve its matching row with ID zero and reconnect with its assigned ID. Never admit general traffic on that recovery exchange.

Group 0 appends the existing one-member extension. A lost reply returns the same assigned ID on retry. D receives full member authority only where the matching committed row is installed. Redial on promotion. Keep learner catch-up and joint consensus under the Raft engine. See `src/server/raft_host.c:17598–17632,17647–17699,17851–17874,20433–20496,20518–20571` and `include/efs/raft.h:64–79,429–436`.

## Connection lifecycle

### One authenticated entry path

Keep one configured daemon TCP port. Disable the UDP responder and unseeded discovery in the first secure build. Require an explicit authenticated bootstrap contact. If discovery returns in a later build, allow it to suggest addresses only. See `src/server/discovery.h:4–17` and `src/server/efsd.c:950–965,2370–2377`.

```text
TCP accept → bounded handshake → verify peer → one encrypted declaration
           → classify from local membership → reserve capacity → handle requests
```

Use a bounded nonblocking admission loop ahead of ordinary workers and the existing member allowance. Remove the plaintext declaration peek and the role-based promotion callback. Start with 64 general handshake slots plus 4 reserved candidate slots per expected peer, capped by the descriptor budget. Use known source addresses only to prioritize scheduling, with per-source fairness. Never grant a member slot from a source IP or declaration bit. Keep separate, bounded formation and join capacity. A shared source host can still contend for a scheduling slot. Preserve network-level filtering on storage hosts.

Use an absolute deadline for TLS and declaration, initially the existing two-second connect budget or the caller's shorter remaining deadline. Measure it on the real network. Do not restart the timer on each partial read. Bound certificate chain bytes, handshake memory, queues and pending registrations before starting a connection thread. Only verified members may consume the existing reserved member allowance. Recheck policy on every request, including the second and later requests. Keep the cap test's ordinary and peer counts independently observable.

### TLS and ownership

Use a maintained OpenSSL 3 release with TLS 1.3 required. The server sets `SSL_VERIFY_PEER | SSL_VERIFY_FAIL_IF_NO_PEER_CERT`, and clients require peer verification. Require negotiated ALPN `efs/29` on both ends, including a check for missing ALPN. Disable early data, session tickets, resumption and post-handshake authentication in this build. Reuse established EFS pools. No TLS negotiation embedded in a plaintext EFS frame. [OpenSSL verification modes](https://docs.openssl.org/3.5/man3/SSL_CTX_set_verify/), [ALPN selection](https://docs.openssl.org/3.5/man3/SSL_CTX_set_alpn_select_cb/), [TLS 1.3 certificate proof](https://datatracker.ietf.org/doc/html/rfc8446#section-4.4.3), [early data and replay](https://datatracker.ietf.org/doc/html/rfc8446#section-8)

| Layer | Implementation decision |
|---|---|
| Connection ownership | One opaque TLS handle per `struct efs_conn` with one I/O owner, a non-owning socket BIO, an immutable peer identity and the verified trust generation. Hand the same object from admission to the worker. Keep existing fd-generation and socket identity checks. |
| Polling | Return ready, failed or a descriptor and required poll events. Attempt nonblocking TLS progress before sleeping. Honor both WANT_READ and WANT_WRITE, pending plaintext and complete buffered records. Retry the same logical operation without changing buffers. |
| PUT quorum | Preserve incremental reply assembly. Never wait for a partial third response when two complete responses suffice. Distinguish a terminal access refusal from a successful fragment acknowledgment. |
| Cancellation | Register handshakes in shutdown tracking. A cancelling thread signals shutdown. The owner alone releases TLS, accounting and descriptor exactly once. No blocking TLS shutdown under a pool or Raft lock. |
| FUSE | Initialize secrets and transport in the serving child or foreground process before its first dial. Preserve the shared 35-second bootstrap bound. During unmount keep the channel available for flush, settlement and revoke, then destroy the pools. |

Implementation references include `include/efs/network.h:56–94`, `src/common/network.c:485–509,609–621`, `src/common/protocol.c:719–747,770–846`, `src/client/write.c:5615–5633,5800–5818,5869–5904`, `src/client/efs_fuse/main.c:657–664,883–905,1381–1434` and `src/client/node_cache.c:1610–1663`. [OpenSSL buffered data](https://docs.openssl.org/3.5/man3/SSL_pending/), [nonblocking I/O](https://docs.openssl.org/3.5/man3/SSL_get_error/)

**Convert every dial path.** Replace bare-fd declaration and RPC helpers in production with `efs_conn` operations. Cover both pooled and one-off calls, including monitoring, membership refresh, offline KV rebuild and redirects. Convert raw polling and direct reads in special reply paths. Do not store credentials in a process-global fd map. Keep raw socket adapters scoped to isolated test transports.

Check `src/server/peer_pool.c:310–337`, `src/client/node_cache.c:331,836,1148,1481–1494,1715`, `src/client/efs_fuse/main.c:787–829`, `src/mgmt/efs_mgmt.c:62–105,4260`, `src/server/efsd.c:1415–1433` and `src/server/raft_host.c:6140–6156`.

## Protocol 29

Use a single coordinated upgrade on fresh stores, as required by `AGENTS.md`. Change the exact protocol version from 28 to 29 and the store identity version from 16 to 17. Reject a different version at the existing read and declaration gates. Keep membership v2, the boot counter, placement salt, fragment and operation identities. No old-client fallback, dual listener or in-place data migration. See `src/server/member_store.c:19–26,113–127`.

### Declaration and request families

Keep EFS's outer length and message type framing inside TLS. Encode all new fields explicitly in network byte order with exact lengths, zero reserved bits and bounded counts. Keep `CLIENT_HELLO` and its reply for version and cluster agreement. Require the provisioned cluster ID on every connection, including a joiner whose local membership is unformed. Carry the assigned node ID or zero, the node boot incarnation where relevant, and the node build identity. Validate these against credential and state on both ends. Remove the caller-supplied server and administrator privilege bits. A second declaration or a request before declaration closes the connection. Heartbeat follows declaration.

**Retire the old network `RAFT_MKFS` request and reply (95/96).** It currently carries FUSE session and write operations, administrator requests and internal submissions. Retain existing implementation functions behind typed, permission-checked entry points. Do not expose an arbitrary log command parameter to public roles. See `src/client/inode_rpc.c:2803,3065,3506–3508,3622,5379–5412`, `src/mgmt/efs_mgmt.c:1425–1436,1740,1996,2246,2887` and `src/server/raft_host.c:18775–18865`.

| Proposed IDs | New request and reply | Permitted meaning |
|---|---|---|
| 187 / 188 | `MOUNT_CONTROL` | Typed session, delegation, ticket and degraded-write operations originating from a mount. |
| 189 / 190 | `ADMIN_CONTROL` | Named operations with specific grants. The CLI cannot grant itself permission. |
| 191 / 192 | `PEER_SUBMIT` | Explicit internal metadata tasks, including the restricted formation exchanges. Check task, sender, group and phase. No generic pass-through. |
| 193 / 194 | `FORWARD` | One authenticated member relaying an authorized operation for its original caller. No recursive envelope. |
| 195 / 196 | `FORMATION_READ` | Member asks a group 0 replica for authoritative completion status, including recovery by nodes with no root replica. |
| 197 / 198 | `JOIN_CONFIRM` | Group 0 coordinator confirms the exact pending join over a second authenticated connection. No invitation, key material or state mutation. |
| 199 | `RPC_ERROR` | Reply only. Carries rejected request type and signed 32-bit EFS status. No protected object data. |

These allocations are proposals against the reviewed tree. Add compile-time uniqueness checks and refuse any conflict with retired or reserved values at integration. Allocate `EFS_MD_CMD_FORMATION_COMPLETE` as log tag 119 and `EFS_KV_KIND_FORMATION_COMPLETE` as KV kind 70. These are separate numbering spaces from the wire enum. Put new codecs in `src/wire/security.c` and `include/efs/wire.h`. Use a fixed prefix for the three control families with a 16-bit operation, group byte and zero flags byte, followed by exactly one operation-specific body. Group-independent operations use an explicit no-group sentinel. Never accept arbitrary embedded commands, unknown subtags or trailing fields.

### Authorization rules

Create `src/server/authorize.c` with a compile-time policy table. Keep the role and operation definitions in `include/efs/authz.h`. Review and test it against the companion request inventory. Do not read permissions from a mutable network input or load the companion file at runtime. Every entry specifies eligible actors, minimum state, length bound, subtype decoder, forwarding rules and the required owner check. Omission denies access. Adding a request without a policy must fail the build's policy test.

| Operation inside a control family | Who may initiate it | Check at the authority |
|---|---|---|
| Session create, lookup, registration, establish and receipt collection | Mount | Principal and UUID match, plus the expected epoch, state and touched shard. Only the owning session can advance its receipt floor. |
| Delegation requests, attribute queries, callbacks and deferred lease operations | Mount | Check the requesting session, inode and generation, current grant and permitted transition. Internal mirror writes remain peer-only. |
| Ticket admission, status, settlement, batches and degraded mark | Mount | Check the owner, ticket identity, target and existing proof rules per item. Storage-side status queries use a separate internal request. |
| End own session | Mount | Require the original principal and expected epoch. The server coordinates the remaining revoke steps. |
| Inspect health and zero-work compaction summary | Monitor or operator with `diagnose` | Return a bounded diagnostic view. Exclude tenant identities, file contents, backend paths and private credentials. |
| Request initial formation | Operator with `form` | May shorten the existing stable-candidate wait. Never bypass approved founders, the minimum count, durable promises or quorum. |
| Compaction with work or replica resynchronization | Operator with `maintenance` | Enforce current limits and replica eligibility. A resync acceptance means queued work. |
| Query policy and expiry controls | Operator with `policy` or `expiry` respectively | Check the exact operation, target and expected version. Preserve existing additional policy and ownership requirements. |
| Inspect holders and fence a named session | Operator with `fence` | Resolve target UUID and expected epoch. Audit initiator and result. Distinguish inspection from starting the revoke. |
| Formation notices, membership additions, group coordination, recovery and cleanup | Approved peer for the task | Verify the named transition and group responsibility. Local-only commands remain local. Manual voter changes and development-only commands stay disabled. |

**C interfaces.** Keep TLS mechanics in common code and membership decisions in the server. The following names are proposed interfaces. The caller owns each result for the lifetime indicated.

| Interface | Responsibility and lifetime |
|---|---|
| `efs_secure_dial(target, expected, deadline, out)` | Returns an authenticated, declared connection or a classified error. Accept an expected endpoint identity, never a caller-selected peer role. |
| `efs_admit_step(pending, events, now)` | Advances the server handshake and bounded declaration without blocking the accept loop. Transfers ownership once or closes the pending object. |
| `efs_authorize_header(conn, type, len, view)` | Rejects impossible role, state, length or direction combinations before body allocation. |
| `efs_authorize_request(conn, decoded, view, out)` | Produces an immutable request context. The caller copies it into any queued work item and keeps the decoded body alive as long as needed. |
| `efs_authz_recheck(context, view)` | Revalidates the generation, principal, membership and operation at the effect boundary. The owning subsystem still validates live object and session state. |

**Enforcement order.** Implement `efs_authorize_header()` before large body allocation and `efs_authorize_request()` on the decoded request before `server_answer_not_running`, any alternate fast path, forwarding or the dispatch switch. Preserve explicit retired-message refusal. Reuse the validated representation instead of interpreting the bytes twice. For large uploads, read a bounded header into staging and verify identity and operation eligibility before allocating or publishing bulk data. No rejected request can create a durable effect.

A connection carries the verified principal, issuer and serial, expiry, expected cluster, authenticated store or service identity and policy generation. Each work item carries a snapshot of the actor, effective origin and scope. Revalidate under the current generation before queue admission and again before a queued item starts an irreversible operation. Serialize generation changes with task registration. Already admitted work that has crossed its commit point must finish consistently. Never run TLS verification while holding the Raft, storage or pool lock.

**Raft.** Before `host_read_control`, coalescing or inbox admission, check the sender against the effective node ID minus one and the destination against the local Raft ID. Preserve the current boot, group, learner, joint-configuration and voter checks. Do not require every server to be a voter. A storage-only member may legitimately forward a request to a voter. See `src/server/raft_host.c:16715,17099–17176` and `include/efs/raft.h:64–79,429–436`.

**Errors.** Add `EFS_ERR_AUTH` (−39, local authentication failure) and `EFS_ERR_ACCESS` (−40, operation denied) to `include/efs/common.h` and the string and client error mappings. An invalid handshake receives no EFS reply. A valid but unauthorized request receives a generic access refusal if its bounded frame was consumed safely. Otherwise close. Recognize `RPC_ERROR` in every reply decoder, including direct and incremental reads. Return access denied to a mount or management caller without retrying as overload, leader movement or session registration. Preserve foreign-cluster, fenced, unformed and genuinely transient transport results. An unexplained close alone cannot establish an authentication verdict or a mutation outcome.

## Sessions, forwarding and storage

**Stable identity.** Assign a 16-byte principal to a mount service. Keep the existing session UUID, epoch and operation sequence. Several pooled connections and later certificate renewals may represent the same owner. A different principal cannot adopt the session. Keep these three identities separate in logs and types.

| Change | Location and behavior |
|---|---|
| Durable owner and participant rows | Extend `efs_session_rec` and `efs_sess_local` with the principal. Append 16 bytes to each encoding, taking 1,032 to 1,048 bytes and 28 to 44 bytes. Use exact lengths. A floor-only local row may lack an established owner. It grants no access until authoritative establishment. Update transaction images, snapshots and size assertions. |
| Creation and admission | The server inserts the verified principal into replicated create and establish commands. Accept duplicate creation only for the same principal and identity. Compare ownership on owner reads, duplicate receipts, retry fast paths and mutations. Same-group registration stays atomic. Cross-group establishment requires a fresh owner check that binds the principal to the UUID and epoch. |
| Forwarding | An authenticated member builds `FORWARD` from the checked request. Include the original role, principal, narrowed grants, issuer/serial, expiry, operation and applicable session identity. Preserve the original operation ID and remaining budget. The destination verifies the immediate member, validates the effective scope and repeats owner checks. No client-supplied origin, role expansion or nested forwarding. If another hop is needed, redirect to the caller. |
| PUT and batching | Pass the principal into the existing storage-to-lane status query. Add it to each queued item and corresponding batch entry. Retain the existing ticket encoding. A batch can contain several mounts. Preserve independent verdicts, current session, admitted ticket, target, generation, checksum and storage-fence checks. Query before taking the write guard, then recheck the durable floor under the guard. |
| End-session and operator fencing | Move the coordinator behind the owner-scoped and operator-scoped typed RPCs. Bind `BEGIN` to the expected old epoch atomically. Keep the storage majority, touched-shard acknowledgments, barrier, `FINISH` and cleanup. Preserve the owner across the transition. Use the existing old-epoch completion row to answer repeat requests without fencing a later epoch. |

At the receiving member, the forwarding assertion is trusted because its producer is an authenticated, authorized daemon in EFS's non-Byzantine model. Check current issuer revocation, grants and expiry at the receiving boundary. Use the original authority on the work item, never a thread-local identity or the last caller on a pooled socket. Internal follow-up work such as transaction completion remains explicitly classified so it can safely finish after a client disconnects.

**Storage reads.** In the first release an enrolled mount is trusted for the single export. Permit its chunk and packed-segment reads under that trust boundary. Keep the current data-proof and durability semantics. A successful certificate check cannot establish per-user POSIX permissions or convert an existing PUT ticket into an independent bearer credential.

**Source map.** Session creation and owner lookup are in `src/client/inode_rpc.c:3051–3078` and `src/server/raft_host.c:3529–3551,17945–18030,22154–22220`. Row codecs and transitions are in `include/efs/session.h:18–56`, `src/meta/session.c:37–56,96–120,187–203,244–274,381–417,563–597` and `src/meta/append_plan.c:22–29`. Follow `src/server/raft_host.c:7941–7976,19227–19255`, `src/server/put_upload.c:114–157`, `src/server/status_batch.h:1–60`, `include/efs/put_ticket.h:30–55` and `src/common/session_revoke.c:469–541` for forwarding, tickets and revoke.

## RDMA and deployment

**Release decision.** Keep the first secure build on authenticated TCP. Map `EFS_TRANSPORT=auto` to protected TCP and report that choice. Refuse strict `rdma` at startup and refuse `RDMA_SETUP` on the wire. A failed authentication attempt can never select another less protected transport.

EFS uses two-sided reliable-connected RDMA. After setup, application messages travel over the queue pair and TCP provides liveness. Protecting the TCP negotiation alone does not protect subsequent DATA or CREDIT messages. See `include/efs/rdma.h:7–22`, `src/common/protocol.c:300–303,426–444`, `src/server/handler.c:1668–1683` and `src/common/rdma.c:1597–1626,1777–1791,1823–1864`.

**Second milestone.** Prototype a separate mutually authenticated TLS 1.3 stream over ordered SEND/RECV using an OpenSSL BIO adapter. Authenticate the same endpoint identities on both channels. Bind the data connection to the precise control connection and negotiated queue pair through a separately reviewed exchange using the standard TLS exporter channel binding. Confirm the binding inside the protected channels before switching. The binding identifies a connection and confers no permissions of its own. Keep this experiment disabled until design review and hardware qualification. [OpenSSL BIO interfaces](https://docs.openssl.org/3.5/man3/SSL_set_bio/), [RFC 9266 §2](https://datatracker.ietf.org/doc/html/rfc9266#section-2)

Protect the complete segmentation envelope and all payloads and credits. Stage received data until authenticated. Only then update credit counters, feed reassembly or expose bytes to a direct destination. Reserve bounded control capacity so a credit update never waits behind exhausted data credits. Cover held scatter/gather sends, direct placement, cancellation and TLS alerts on the control socket. Fail both channels together. Preserve a secure TCP-only option if the experiment cannot meet safety or performance requirements.

### Operations and observability

Until this design ships, operate alpha on restricted, managed hosts. Limit daemon traffic at the host and network boundaries, isolate the RDMA fabric and disable discovery when using explicit contacts. Any ordinary process on an allowed compute host may share that host's network reachability. Keep the mount key available only to the trusted service account. [NIST SP 800-207](https://csrc.nist.gov/pubs/sp/800/207/final)

Report identity class, current formation stage, credential expiry, revocation freshness and protected transport in authenticated status. Count handshake failures, wrong cluster, identity mismatch, policy denial, reserved-slot use and admission timeouts separately. Rate-limit repeated failures. Audit enrollment, formation, privileged changes, fencing, renewal and revocation with decision, reason, subject, authenticated forwarder, target and membership revision. Omit private keys, full certificates, raw session secrets, file contents and request bodies. Keep these records outside the exported filesystem.

If the trust service is unavailable, use locally validated material only until its deadlines. On expiry, preserve administrative recovery through the external provisioning channel. If a group loses quorum, follow ordinary quorum recovery with the same trusted stores. Never reactivate founding permissions to restore service. If keys are suspected compromised, isolate the affected host, distribute revocation, invalidate live access and reissue only after independently verifying ownership.

## Implementation sequence

Each row is a reviewable change set. Intermediate commits are development work. Ship only a complete protected build on a newly initialized cluster. The first patch should establish the policy inventory, tests and a clear distinction between a local call and a network caller. It can be reviewed without changing on-disk state.

| Order | Files to add or change | Deliverable and exit condition |
|---|---|---|
| 1. Define the policy | New `include/efs/authz.h`, `src/server/authorize.c`, `tests/test_endpoint_policy.py`. Update `include/efs/protocol.h`, `include/efs/common.h`, `src/common/common.c` and `src/server/handler.c`. | Define actors, state, scopes and error handling. Lock down the inventory of 65 existing requests plus the new request families. Test the policy in isolation. Satisfy K656's full-suite sender inventory requirement before replacing its diagnostic. |
| 2. Provision identities | New `tools/efs-pki/`, `include/efs/identity.h`, `src/common/identity.c`. Update `src/server/member_store.c`, `src/server/efsd.c`, `include/efs/cli_help.h` and both service wrappers. | Offline issuance and revocation, durable preparation, renewal, local file validation and CLI handling work with no signing key in the daemon. |
| 3. Secure every connection | New `src/common/tls.c`, `src/server/admission.c`. Update `include/efs/network.h`, `src/common/network.c`, `src/common/protocol.c`, `src/server/peer_pool.c`, `src/client/node_cache.c`, `src/client/write.c`, FUSE startup, management and rebuild dials. | One verified identity per connection. No bare-fd EFS I/O in production. Check admission under load, partial replies and shutdown. Add `pkg-config openssl` to normal, fault, test and standalone links after the static library. Check `Makefile:95–101,134–135,1408–1415,1443–1444,1878–1885` and `scripts/decoder_check.py:42`. |
| 4. Secure formation and membership | New `src/server/formation.c` for state checks and retry decisions. Update `src/server/cluster.c`, `src/server/raft_host.c`, metadata apply, KV key codecs, recovery and FUSE readiness. | Exercise the promised-to-formed transition, completion record and later additions. Keep host locking and proposal ownership in the Raft host. No client service before completion. |
| 5. Split RPCs and enforce owner checks | New `src/wire/security.c`. Update `src/client/inode_rpc.c`, `src/mgmt/efs_mgmt.c`, `src/common/session_revoke.c`, `src/meta/session.c`, `src/server/put_upload.c`, `src/server/status_batch.h` and Raft submission and forwarding. | Typed commands, principal-bound sessions, revocation, item-specific authorization and audit. Remove the old network submission envelope. Verify no direct or forwarded route expands privileges. |
| 6. Qualify and ship | Update `tests/`, `scripts/tests_for.py`, `docs/using/alpha-1.0-guide.md` or its beta successor, operating runbooks and status references. | Prove protected TCP independently. Document signing, rotation, restore, supported transports and remaining trust assumptions. Qualify native RDMA separately before enabling it. |

## Acceptance tests

These are proposed release checks. None of these runtime results is claimed by this review. Use the repository's test selection guide, designated storage and mount locations, and a dedicated test issuer. No private test key belongs in the repository or a production image.

| Behavior | Required observation | Existing fixtures to extend |
|---|---|---|
| Identity and authorization | Unknown, missing, expired, revoked, wrong-purpose, foreign-cluster or wrong-store credentials yield no protected operation. Recheck later requests on the same channel. Test every allowed and denied role, state, subtype and forwarding combination. | `tests/test_declaration_gate.c`, `tests/test_declaration_gate_handler.py`, `tests/test_k395_member_types.py`, `tests/test_retired_messages.py` |
| First cluster | Two founders wait. A later-join certificate cannot form the cluster. The approved third store permits formation. Interrupt after the promise, MKFS, SALT and completion. Observe one unchanged initial roster, no early mount and automatic recovery. | `tests/test_k498_init_once.py`, `tests/test_k498_unformed_inbox.py`, `tests/test_k33_autoid.py`, `tests/test_k33_join_retry.py` |
| Membership and persistence | Add a fourth store through a non-owner, including a lost reply. Verify group 2 learner transition, seed loss, snapshot restoration, rebuild and a new cluster reusing addresses. Completion survives growth. | `tests/test_k33_growth.py`, `tests/test_k33_interrupt.py`, `tests/test_k33_seed_loss.py`, `tests/test_k398_reformat.py`, `tests/test_snap_import_host.c`, `tests/test_k548_rebuild.py` |
| Owners and tickets | Two mounts write concurrently, including mixed-owner ticket batches. Preserve retry identities. Cross-owner requests have no effect. Clean unmount and operator fencing work with a member down. Repeated end-session cannot advance another epoch. | `tests/test_session.c`, `tests/test_session_finish_retry.py`, `tests/test_put_ticket_batch.py`, `tests/test_put_upload_server.c`, `tests/test_k54_member_down_fence.py` |
| Client behavior | Mounted lookup, create, rename, locking, packed and unpacked reads, write, fsync, statfs, redirects and clean unmount produce correct results. Monitor and operator grants stay separate. | `tests/test_k33_payload.py`, `tests/test_k414_boot_bound.py`, `tests/test_k414_held_status.py`, `tests/test_k398_late_join.c` |
| Resource limits and rotation | A restarting member connects under a full ordinary cap. Invalid identities consume no member slots. A partial reply never blocks quorum. No leaked slots, TLS handles or stalled shutdown. Rotate keys during I/O and check both live and new connections after revocation. | `tests/test_k395_member_allowance.py`, `tests/test_put_reply_deadline.py`, `tests/test_shutdown_blocked_io.py`, plus new credential lifecycle fixtures |
| RDMA | First build refuses strict RDMA and cannot downgrade. Later qualification repeats authorization tests on physical verbs devices and checks protected data, credits, direct buffers, setup and teardown. Record absent hardware as NOTRUN. | `tests/test_rdma_setup_reentry.py`, `tests/test_rdma_segmented.c`, `tests/test_qualify_rdma_live.py` |

For each denial, assert both the caller result and the protected state that must remain unchanged. For each valid operation, assert application-visible results through an independent mount where applicable. Test credential expiration during a request separately from a request already committed before revocation.

**Performance decision.** Compare identical disposable three- and four-host deployments with the current TCP baseline. Report cold connection and mount time, pooled small-file p50/p99 latency, large sequential throughput, CPU per GiB, memory per idle connection and recovery under the connection cap. Separate handshake cost from steady-state operation. Require the existing boot and RPC deadlines, no per-fragment CA call or new quorum read, and no correctness regressions. Set throughput targets from measured hardware results before making a performance claim.

## Request policy appendix

This table accounts for all 65 requests in the reviewed `include/efs/protocol.h:48–328`. The common `EFS_MSG_` prefix is omitted. The [machine-readable inventory](efs-request-policy.json) includes each current ID, proposed disposition, eligible actors, required checks and whether forwarding is permitted. The six new request families are listed under [Protocol 29](#protocol-29). The actor column describes the original caller. A verified member can also forward specifically permitted operations while preserving the caller’s identity and limits. An eligible role is only the first check. Unknown operations, disallowed states, reply-only messages and unlisted subtypes always fail closed.

| Request family | Eligible actor | Proposed production rule |
|---|---|---|
| `CLIENT_HELLO` | authenticated | All verified actors, exactly once. Require the configured cluster and exact protocol. Verify node build and identity when applicable. |
| `HEARTBEAT` | founder, member | Named founders and committed members only, after declaration. |
| `HELLO` | candidate, founder, member | Check enrollment, promise, direct member refresh and relay separately. A relay is a hint. |
| `LIST_NODES` | mount, monitor, operator | Mount or operational contacts. Limit results to the actor’s permitted view. |
| `MEMBERSHIP_READ` | candidate, founder, member, mount | Member availability preflight, peer recovery or mount membership. Each address is a lead until verified against the approved issuer and expected member. |
| `RAFT_STATUS`, `STATUS` | monitor, operator, mount, member | Role-specific views. Permit health, mount readiness, capacity and member recovery checks. |
| `RDMA_SETUP` | None | Disabled until a protected RDMA build is separately qualified. |
| `RAFT` | founder, member | Verify sender, destination, boot and group, including founder and learner exceptions. Keep voting rules. |
| `RAFT_MKFS` | None | Retire the network envelope and its reply. Replace with the separately typed control requests. |
| `INODE_LOOKUP`, `INODE_GETATTR`, `INODE_READDIR`, `INODE_READLINK`, `INODE_GETCHUNKS`, `INODE_WRITER_VIEW` | mount, member | Mount reads, validated forwarding, or narrowly classified internal reads. No general peer access to a mount identity. |
| `INODE_LOOKUP_PATH` | mount, operator | Mount lookup or operator expiry path resolution with the expiry grant. |
| `INODE_APPEND_HOLDERS` | mount, operator | Mount coordination or operator holder inspection with the fence grant. |
| `INODE_CREATE`, `INODE_UNLINK`, `INODE_SETATTR`, `INODE_LINK`, `INODE_RENAME_AT`, `INODE_APPEND`, `INODE_HOLD`, `INODE_FLOCK` | mount | Check ownership, epoch, operation ID and lock or mutation semantics for the applicable operation. |
| `CREATE_RETAINED`, `RETAINED_ABANDON`, `REPORT_CHUNKS` | mount | Limit to the originating session, operation and publication state. |
| `GET_FEATURES`, `QUERY_SNAPSHOT`, `XATTR` | mount | Apply query policy and distinguish attribute reads from mutations. |
| `GET_CHUNK`, `GET_SEGMENT` | mount, member | Trusted mount reads or authorized internal storage work such as packing and repair. |
| `PUT_CHUNK` | mount | Exact admitted ticket, principal, session, target, checksum and storage fence. |
| `DATA_PROVE` | mount | Retain exact fragment and earlier-incarnation proof requirements. |
| `DATA_COMMIT` | mount, member | Durability barrier for a trusted mount or internal storage operation. |
| `LANE_WRITER_VIEW`, `LANE_BOOTSTRAP`, `PUBLICATION`, `PUBLICATION_STATUS`, `PUBLICATION_RETIRE` | member | Internal group, publication and writer checks only. |
| `STORAGE_SESSION_FENCE`, `INODE_ROWS_READ`, `PACK_OBJECT_READ`, `RECOVERY_SCAN`, `SEGMENT_AUDIT` | member | Check task and target. Before readiness permit only essential recovery for an authenticated committed peer. |
| `PUT_SEGMENT`, `REBUILD_PUT`, `PUT_ORPHAN_DELETE`, `GC_INODE_BATCH`, `GC_SEGMENT_BATCH`, `GC_FRAG_BATCH` | member | Authorized maintenance only. Validate target, generation, durable marks, tickets and each batch item as applicable. |
| `VERSION`, `IO_STATS`, `GC_STATUS`, `SYNC_STATS`, `SETTINGS` | monitor, operator | Bounded, redacted diagnostics. Operators require diagnose. Limit pre-ready calls to boot-safe status. |
| `PACK_COMPACT` | monitor, operator | Zero-segment summary requires monitor or diagnose. Positive work requires operator maintenance. |
| `RAFT_RESYNC` | operator | Operator maintenance grant, eligible replica and a valid recovery target. |
| `BENCH_PUT`, `KV_DIGEST`, `RAFT_STEP_DOWN`, `SHRINK_QUOTA`, `QUERY_STATS` | None | Unavailable to production credentials, including operators. |

**Review evidence.** A static comparison at the recorded revision matched the 65 non-reply enum names against the 64 request cases in `server_handle_conn` and the separately handled declaration. Every name appears once in the appendix and companion inventory. The proposed codes were compared with current definitions in their respective namespaces. These checks cover inventory and numbering only. They do not establish runtime enforcement, nested-operation completeness, availability or performance.
