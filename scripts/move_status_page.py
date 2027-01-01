#!/usr/bin/env python3
"""Move one docs/status page to docs/status/archive and correct Markdown links.

Usage: python3 scripts/move_status_page.py <page>[.md]
Prints every file and line whose link targets changed. The generated
architecture artifacts are not edited here; regenerate them afterwards with
python3 docs/gen-architecture-full.py (after pointing its APPENDICES at the
new paths).
"""
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS = "docs/status"
LINK = re.compile(r"(\]\(\s*<?)([^)\s>]+)")
REF = re.compile(r"^(\s{0,3}\[[^\]]+\]:\s*<?)([^\s>]+)(.*)$", re.S)
GENERATED = {
    "docs/how-it-works/architecture-full.md",
    "docs/how-it-works/architecture.html",
}
K_HEADING = "## K. Stage 1: known defects in the alpha scope"


def git(*args):
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def is_relative(target):
    return not (
        re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target)
        or target.startswith(("#", "/"))
    )


def split_target(target):
    m = re.match(r"([^?#]*)(.*)", target, re.S)
    return m.group(1), m.group(2)


def resolve(source, target):
    rel, _ = split_target(target)
    base = "/" if rel.startswith("/") else posixpath.dirname(source)
    if rel.startswith("/"):
        return posixpath.normpath(rel.lstrip("/"))
    return posixpath.normpath(posixpath.join(base, rel))


def relative(target_path, source_dir, original_rel):
    out = posixpath.relpath(target_path, source_dir or ".")
    if original_rel.endswith("/") and not out.endswith("/"):
        out += "/"
    if original_rel.startswith("./") and not out.startswith("../"):
        out = "./" + out
    return out


def protected(f):
    return (
        (f.startswith("docs/release-notes/alpha-1.0") and posixpath.dirname(f) == "docs/release-notes" and f.endswith(".md"))
        or posixpath.basename(f) in ("CLAUDE.md", "AGENTS.md")
        or f.startswith(("src/", "include/", "tests/", "graphify-out/"))
    )


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: move_status_page.py <page>[.md]")
    name = posixpath.basename(sys.argv[1])
    if not name.endswith(".md"):
        name += ".md"
    old = f"{STATUS}/{name}"
    new = f"{STATUS}/archive/{name}"
    tracked = [f for f in git("ls-files", "-z").split("\0") if f]
    if old not in tracked:
        sys.exit(f"move_status_page: {old} is not a tracked file")
    if (ROOT / new).exists():
        sys.exit(f"move_status_page: {new} already exists")

    def read(f):
        with open(ROOT / f, encoding="utf-8", newline="") as h:
            return h.read()

    def targets(line):
        spans = [(m.start(2), m.end(2)) for m in LINK.finditer(line)]
        m = REF.match(line)
        if m:
            spans.append((m.start(2), m.end(2)))
        return sorted(set(spans))

    md = [f for f in tracked if f.endswith(".md") and (ROOT / f).is_file() and not (ROOT / f).is_symlink()]

    # A page linked by a released note does not move.
    for f in md:
        if f.startswith("docs/release-notes/alpha-1.0") and posixpath.dirname(f) == "docs/release-notes":
            for n, line in enumerate(read(f).splitlines(), 1):
                for a, b in targets(line):
                    t = line[a:b]
                    if (is_relative(t) or t.startswith("/")) and resolve(f, t) == old:
                        sys.exit(f"move_status_page: {old} stays; {f}:{n} links to it")

    changes = {}
    for f in md:
        if f in GENERATED:
            continue
        text = read(f)
        destination = new if f == old else f
        in_k = False
        out = []
        changed = False
        for n, line in enumerate(text.splitlines(keepends=True), 1):
            if f == f"{STATUS}/alpha-1.0-2plus1-checklist.md":
                bare = line.rstrip("\r\n")
                if bare == K_HEADING:
                    in_k = True
                elif in_k and re.match(r"#{1,6}\s", bare):
                    in_k = False

            result = line
            for a, b in reversed(targets(line)):
                t = line[a:b]
                if not is_relative(t):
                    continue
                rel, rest = split_target(t)
                if not rel:
                    continue
                resolved = resolve(f, t)
                if f != old and resolved != old:
                    continue
                moved_target = new if resolved == old else resolved
                if f == old:
                    candidate = relative(moved_target, posixpath.dirname(destination), rel) + rest
                else:
                    candidate = relative(moved_target, posixpath.dirname(f), rel) + rest
                if candidate != t:
                    if protected(f) or in_k:
                        print(f"skipped protected {f}:{n}: {t}", file=sys.stderr)
                        continue
                    result = result[:a] + candidate + result[b:]
            if result != line:
                changed = True
                print(f"{destination}:{n}: changed links")
            out.append(result)
        if changed:
            changes[destination] = "".join(out)

    git("mv", old, new)
    for f, text in changes.items():
        with open(ROOT / f, "w", encoding="utf-8", newline="") as h:
            h.write(text)


if __name__ == "__main__":
    main()
