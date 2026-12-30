#!/usr/bin/env python3
"""D173: an existing identity is checked before anything is written; a joiner's is created only after storage init."""
import contextlib
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from fixture_work import fixture_work
import tempfile
import time

from k33_daemons import claim_port
from sanitize_env import cflags, libefs
from store_root import store_dir

REPO = Path(__file__).resolve().parents[1]
SERVER = REPO / "tests/faults/efsd"
# A mode/version mismatch with the checksum recomputed.
AGE = r"""
#include "efs/checksum.h"
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    static unsigned char b[1 << 20];
    FILE *f = fopen(argv[1], "r+b");
    size_t n = f ? fread(b, 1, sizeof(b), f) : 0;
    if (argc != 2 || n < 64) return 1;
    b[11] = b[11] == 16 ? 18 : 16;
    efs_hash(b, n - 32, b + n - 32);
    rewind(f);
    return fwrite(b, 1, n, f) != n || fclose(f);
}
"""


def snapshot(root):
    """Every entry under the store: name, kind, size and content."""
    out = []
    for p in sorted(Path(root).rglob("*")):
        info = p.lstat()
        data = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""
        out.append((str(p.relative_to(root)), info.st_mode, info.st_size if p.is_file() else 0, data))
    return out


def main(work):
    env = {k: v for k, v in os.environ.items() if not k.startswith("EFS_FAULT_")}
    env["EFS_TRANSPORT"] = "tcp"
    age = work / "age"
    subprocess.run([os.environ.get("CC", "cc"), *cflags(), "-I", str(REPO / "include"), "-x", "c", "-", "-x", "none",
                    str(libefs()), "-pthread", "-o", str(age)], input=AGE, text=True, check=True)

    with contextlib.ExitStack() as held:
        def endpoint():
            port, sock = claim_port("127.0.0.1")
            assert not 17000 <= port < 18000
            held.enter_context(contextlib.closing(sock))
            return f"127.0.0.1:{port}"

        own = {}  # a store that has served keeps its endpoint

        def command(root, meta):
            options = ["--metadata-only"] if meta else ["--quota", "1G"]
            return [str(SERVER), own.get(root) or endpoint(), str(root), *options, "--discovery-port", "0"]

        def serves(root, meta, kill=False):
            log = work / "serve.log"
            with log.open("wb") as out:
                argv = command(root, meta)
                if not (root / "mdraft/identity.bin").exists():  # K498: found the cluster once
                    subprocess.run([argv[0], "--init-cluster", *argv[1:]], env=env, check=True, timeout=20)
                own[root] = argv[1]
                p = subprocess.Popen(argv, env=env, stdout=out, stderr=subprocess.STDOUT)
                try:
                    deadline = time.monotonic() + 20
                    while "listening on" not in log.read_text(errors="replace"):
                        assert p.poll() is None and time.monotonic() < deadline, log.read_text(errors="replace")
                        time.sleep(0.05)
                    p.kill() if kill else p.terminate()
                    assert p.wait(timeout=20) == (-9 if kill else 0), log.read_text(errors="replace")
                finally:
                    if p.poll() is None:
                        p.kill()
                        p.wait()

        def said(log, p, text):
            deadline = time.monotonic() + 20
            while text not in log.read_text(errors="replace"):
                assert p.poll() is None and time.monotonic() < deadline, (text, log.read_text(errors="replace")[-2000:])
                time.sleep(0.05)

        def refused(root, meta, text):
            before = snapshot(root)
            run = subprocess.run(command(root, meta), env=env, capture_output=True, text=True, timeout=20)
            assert run.returncode != 0 and text in run.stdout + run.stderr, (run.returncode, run.stdout + run.stderr)
            assert snapshot(root) == before, "a refused start changed the store"
            return run.stdout + run.stderr

        # A joiner's first start refused by the storage init leaves no identity (K498: a plain start creates none).
        full = store_dir(work / "full")
        (full / "data").write_text("not a directory")
        argv = command(full, False)
        argv[1:2] = ["--join", endpoint(), "--listen", argv[1]]
        run = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=20)
        assert run.returncode != 0 and "O_DIRECT" in run.stdout + run.stderr, run.stdout + run.stderr
        assert not (full / "mdraft/identity.bin").exists(), "a refused first start left an identity"
        (full / "data").rename(work / "refused-data-file")
        serves(full, False)  # another address
        print("storage-init refusal leaves no identity, the next start serves PASS", flush=True)

        meta = store_dir(work / "meta")
        for option, value in (("--writers", "1"), ("--quota", "1G"), ("--meta-storage", str(full))):
            out = subprocess.run([*command(meta, True), option, value], env=env,
                                 capture_output=True, text=True, timeout=20)
            assert out.returncode == 1 and option in out.stderr and "no storage options" in out.stderr, out.stderr
            assert not snapshot(meta)
        serves(meta, True)

        # A different full-mode control directory must not hide an identity.
        separate = store_dir(work / "separate")
        before = snapshot(full)
        out = subprocess.run([*command(full, False), "--meta-storage", str(separate)], env=env,
                             capture_output=True, text=True, timeout=20)
        assert out.returncode == 1 and "holds another member identity" in out.stderr, out.stderr
        assert snapshot(full) == before and not snapshot(separate)

        # The record of a clean stop must not outlive the next start: kill -9 leaves none.
        for root, mode, record in ((full, False, "log/efsd.exit"), (meta, True, "mdraft/log/efsd.exit")):
            assert (root / record).is_file(), f"no exit record after a clean stop: {record}"
            old = (root / record).read_bytes(), (root / "mdraft/boot.bin").read_bytes()
            wrong = command(root, mode)
            wrong[1] = endpoint()
            out = subprocess.run(wrong, env=env, capture_output=True, text=True, timeout=20)
            assert out.returncode == 1 and "a member keeps its endpoint" in out.stderr, out.stderr
            assert old == ((root / record).read_bytes(), (root / "mdraft/boot.bin").read_bytes())
            serves(root, mode, kill=True)
            assert not (root / record).exists(), f"the previous stop's record survived a start and a kill -9: {record}"
        print("an old exit record is removed at start, both modes PASS", flush=True)
        # Both stores founded a cluster: told to start with the mode they have, never to empty them.
        for root, meta_mode, mine, asked, flag in ((full, True, "full", "metadata-only", "without"),
                                                   (meta, False, "metadata-only", "full", "with")):
            out = refused(root, meta_mode, f"member mode mismatch: this member is {mine} and this start asks for "
                          f"{asked}. Start it with the mode it has, {flag} --metadata-only")
            assert "empty" not in out, out
        print("wrong mode refused both ways, store unchanged PASS", flush=True)

        def joining(store, meta_mode, seed, endpoint_):
            argv = command(store, meta_mode)
            argv[1:2] = ["--join", own[seed], "--listen", endpoint_]
            return argv

        def run(argv, extra=None):
            return subprocess.run(argv, env={**env, **(extra or {})}, capture_output=True, text=True, timeout=20)

        def token(store):
            return (store / "mdraft/identity.bin").read_bytes()[24:32]

        @contextlib.contextmanager
        def running(argv, name):
            path = work / name
            with path.open("wb") as out2:
                q = subprocess.Popen(argv, env=env, stdout=out2, stderr=subprocess.STDOUT)
                try:
                    yield q, path
                finally:
                    q.terminate()  # a clean stop takes its own durability record with it
                    try:
                        q.wait(timeout=20)
                    finally:
                        q.kill()

        def waits(argv, seed):
            with running(argv, "waiting.log") as (q, path):
                said(path, q, f"join: waiting at {own[seed]}: cluster ")
                said(path, q, "is forming (2 joined; formation needs 3)")
                return path.read_text(errors="replace")

        names = ("full", "metadata-only")
        # A member of the other mode asking to join a running one is refused, and the same store then joins in the
        # right mode. The running member's identity, its committed membership included, stays as it was.
        for seed, seed_meta in ((meta, True), (full, False)):
            mine, theirs = names[not seed_meta], names[seed_meta]
            with running(command(seed, seed_meta), "seed.log") as (p, log):
                said(log, p, "listening on")
                identity = (seed / "mdraft/identity.bin").read_bytes()

                def refused_join(store, endpoint_):
                    out = run(joining(store, not seed_meta, seed, endpoint_))
                    text = f"Join refused by {own[seed]}: member mode mismatch (this member: {mine}, cluster: {theirs})"
                    assert out.returncode != 0 and text in out.stdout + out.stderr, out.stdout + out.stderr
                    said(log, p, f"member mode mismatch: refused {endpoint_} ({mine} member; this cluster is {theirs})")

                def joiner_store(name):
                    store = store_dir(work / f"{name}-{int(seed_meta)}")
                    return store, endpoint()

                joiner, ep = joiner_store("join")
                refused_join(joiner, ep)
                kept = token(joiner)
                assert p.poll() is None and (seed / "mdraft/identity.bin").read_bytes() == identity

                # Without --join the mode does not change.
                before = snapshot(joiner)
                plain = command(joiner, seed_meta)
                plain[1] = ep
                out = run(plain)
                assert out.returncode != 0 and "start it with --join to change the mode" in out.stdout + out.stderr, \
                    out.stdout + out.stderr
                assert snapshot(joiner) == before

                text = waits(joining(joiner, seed_meta, seed, ep), seed)
                assert f"holds no membership record; it now joins as {theirs}" in text, text
                assert ("removed what its full start left:" in text) == seed_meta, text
                assert token(joiner) == kept

                # Listed by the seed and waiting: the other mode is refused by the cluster, the right one is taken back.
                refused_join(joiner, ep)
                assert token(joiner) == kept
                waits(joining(joiner, seed_meta, seed, ep), seed)
                assert token(joiner) == kept

                # A joiner still running is not touched by a second start in the other mode.
                with running(joining(joiner, seed_meta, seed, ep), "holder.log") as (q, path):
                    said(path, q, "join: waiting at ")
                    names_before = sorted(x.name for x in joiner.iterdir())
                    out = run(joining(joiner, not seed_meta, seed, endpoint()))
                    assert out.returncode != 0 and q.poll() is None, out.stdout + out.stderr
                    assert sorted(x.name for x in joiner.iterdir()) == names_before, sorted(joiner.iterdir())

                # A member that did join refuses another mode, with --join too.
                founder = meta if not seed_meta else full
                before = snapshot(founder)
                out = run(joining(founder, seed_meta, seed, own[founder]))
                assert out.returncode != 0 and "Start it with the mode it has" in out.stdout + out.stderr, out.stderr
                assert snapshot(founder) == before

                if not seed_meta:
                    continue
                # The root owner and marker must both be valid before the retry removes anything.
                guarded, ep6 = joiner_store("guarded")
                refused_join(guarded, ep6)
                with (guarded / ".efs-engine-lock").open("r+b") as owner:
                    fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    before = snapshot(guarded)
                    out = run(joining(guarded, True, seed, ep6))
                    assert out.returncode != 0 and "cannot lock the full root" in out.stderr, out.stderr
                    assert snapshot(guarded) == before
                marker = guarded / ".efs-engine"
                damaged = bytearray(marker.read_bytes())
                assert len(damaged) == 128
                damaged[-1] ^= 1
                marker.write_bytes(damaged)
                before = snapshot(guarded)
                out = run(joining(guarded, True, seed, ep6))
                assert out.returncode != 0 and "not the marker of a single storage root" in out.stderr, out.stderr
                assert snapshot(guarded) == before

                # A full joiner that was killed leaves its durability record, and a later clean stop restores it. Both
                # retries remove it (the fault stops them before the store joins).
                for later in (False, True):
                    killed, ep4 = joiner_store(f"killed{int(later)}")
                    argv = command(killed, False)
                    argv[1:2] = ["--join", endpoint(), "--listen", ep4]
                    with running(argv, "killed.log") as (q, path):
                        said(path, q, "does not answer; retrying")
                        q.kill()
                        q.wait()
                    if later:
                        with running(argv, "stopped.log") as (q, path):
                            said(path, q, "does not answer; retrying")
                    assert (killed / ".efs-durable-epoch").is_file()
                    out = run(joining(killed, True, seed, ep4), {"EFS_FAULT_MEMBER_EXIT": "after-mode-clear"})
                    assert out.returncode == 86 and ".efs-durable-epoch" in out.stderr, (out.returncode, out.stderr)
                    assert sorted(x.name for x in killed.iterdir()) == ["mdraft"]

                # An interrupted start's two other leftovers stay refused by name, each saying the way out.
                for name, way in ((".efs-engine.tmp.abc123", "safe to remove by hand while this store has not joined"),
                                  ("data/.efs-direct-io-probe.1", "start once as a full member and stop it")):
                    other, ep5 = joiner_store("left" + str(len(name)))
                    refused_join(other, ep5)
                    (other / name).write_text("x")
                    before = snapshot(other)
                    out = run(joining(other, True, seed, ep5))
                    assert out.returncode != 0 and f"/{name} is a leftover" in out.stderr and way in out.stderr, out.stderr
                    assert snapshot(other) == before

                # What a full start did not leave is kept, and nothing is touched.
                for extra in ("data/a-file", "a-file"):
                    other, ep2 = joiner_store("extra" + extra.replace("/", "-"))
                    refused_join(other, ep2)
                    (other / extra).write_text("keep")
                    before = snapshot(other)
                    out = run(joining(other, True, seed, ep2))
                    assert out.returncode != 0 and f"/{extra.split('/')[0]} is not something" in out.stderr, out.stderr
                    assert snapshot(other) == before

                # Killed after the removal, before the identity is rewritten: either command finishes it.
                cut, ep3 = joiner_store("cut")
                refused_join(cut, ep3)
                out = run(joining(cut, True, seed, ep3), {"EFS_FAULT_MEMBER_EXIT": "after-mode-clear"})
                assert out.returncode == 86, (out.returncode, out.stderr)
                assert sorted(x.name for x in cut.iterdir()) == ["mdraft"]
                refused_join(cut, ep3)  # the full command: its start puts the leavings back
                assert (cut / "data").is_dir() and (cut / ".efs-engine").is_file()
                out = run(joining(cut, True, seed, ep3), {"EFS_FAULT_MEMBER_EXIT": "after-mode-clear"})
                assert out.returncode == 86, out.stderr
                # The seed already lists one store, so this admission completes the formation.
                with running(joining(cut, True, seed, ep3), "cut.log") as (q, path):
                    said(path, q, "promised the formation proposal")
        print("wrong flag refused by the seed, the same store admitted with the right one, both ways PASS", flush=True)

        for root, mode in ((full, False), (meta, True)):
            subprocess.run([str(age), str(root / "mdraft/identity.bin")], check=True)
            for asked in (mode, not mode):
                refused(root, asked, "another version (16, this build reads 18)" if mode else "another version (18, this build reads 16)")
        print("wrong identity version refused in either mode, store unchanged PASS", flush=True)


if __name__ == "__main__":
    if sys.platform != "linux":
        sys.exit("D173 start-order test requires Linux")
    if not SERVER.is_file():
        sys.exit("build tests/faults/efsd first")
    with fixture_work(prefix="d173-order-") as tmp:
        main(Path(tmp))
