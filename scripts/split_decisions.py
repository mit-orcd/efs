#!/usr/bin/env python3
"""Split docs/status/decisions.md into an index and one page per month.

Usage: python3 scripts/split_decisions.py [--root DIR]
Headings remain in decisions.md. Running the script again changes nothing.
"""
import argparse
import posixpath
import re
from pathlib import Path

MONTHS = ["January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December"]
MONTH_NUM = {}
for i, name in enumerate(MONTHS, 1):
    MONTH_NUM[name.lower()] = i
    MONTH_NUM[name[:3].lower()] = i
MONTH_NUM["sept"] = 9
MONTH_RE = re.compile(
    r"\b(" + "|".join(sorted(MONTH_NUM, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)
LINK = re.compile(r"(\]\(\s*<?)([^)\s>]+)")
REF = re.compile(r"^(\s{0,3}\[[^\]]+\]:\s*<?)([^\s>]+)", re.M)
MARKER = re.compile(
    r"Full text: \[decisions/(?P<key>\d{4}-\d{2}|undated)\.md\]"
    r"\(decisions/(?P=key)\.md#[^)]*\)\r?\n?"
)


def slug(text):
    h = re.sub(r"[`*]", "", text)
    h = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", h)
    h = re.sub(r"[^\w\s-]", "", h, flags=re.UNICODE).lower()
    return h.replace(" ", "-")


def anchors(lines):
    """Map line indexes of headings to GitHub-style anchors."""
    seen = {}
    out = {}
    for i, line in enumerate(lines):
        m = re.match(r"#{1,6}\s+(.*?)\s*$", line)
        if not m:
            continue
        base = slug(m.group(1))
        n = seen.get(base, 0)
        candidate = base if n == 0 else f"{base}-{n}"
        while candidate in seen and candidate != base:
            n += 1
            candidate = f"{base}-{n}"
        seen[base] = n + 1
        if candidate != base:
            seen[candidate] = 1
        out[i] = candidate
    return out


def month_of(heading):
    # Prefer a month followed by a day number, which is how decisions are dated.
    matches = list(MONTH_RE.finditer(heading))
    dated = [m for m in matches if re.match(r"\.?\s+\d{1,2}\b|\d{1,2}\b", heading[m.end():])]
    if dated or matches:
        m = (dated or matches)[0]
        # A year written after the day wins; headings without one are from 2026.
        year = re.match(r"\.?\s*\d{1,2},?\s+(20\d\d)\b", heading[m.end():])
        return f"{year.group(1) if year else 2026}-{MONTH_NUM[m.group(1).lower()]:02d}"
    iso = re.search(r"\b2026-(0[1-9]|1[0-2])(?:-\d{2})?\b", heading)
    if iso:
        return "2026-" + iso.group(1)
    return "undated"


def read(p):
    with open(p, encoding="utf-8", newline="") as h:
        return h.read()


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as h:
        h.write(text)


def lines_of(text):
    # Split only on newline characters, preserving every line ending.
    return re.findall(r"[^\n]*\n|[^\n]+$", text)


def rebase(text):
    def fix_target(t):
        if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", t) or t.startswith("/"):
            return t
        if t.startswith("#"):
            # Every heading remains in the index.
            return "../decisions.md" + t
        m = re.match(r"([^?#]*)(.*)", t, re.S)
        rel, rest = m.group(1), m.group(2)
        if not rel:
            return t
        resolved = posixpath.normpath(posixpath.join("docs/status", rel))
        out = posixpath.relpath(resolved, "docs/status/decisions")
        if rel.endswith("/") and not out.endswith("/"):
            out += "/"
        return out + rest

    text = LINK.sub(lambda m: m.group(1) + fix_target(m.group(2)), text)
    return REF.sub(lambda m: m.group(1) + fix_target(m.group(2)), text)


def header(key):
    if key == "undated":
        title = "# Decisions without a date 2026"
    else:
        title = f"# Decisions of {MONTHS[int(key[5:]) - 1]} 2026"
    return title + "\n\n[Back to decisions](../decisions.md)\n\n"


def split(root):
    status = Path(root) / "docs" / "status"
    index = status / "decisions.md"
    original = read(index)
    lines = lines_of(original)
    source_anchors = anchors(lines)

    first = next((i for i, l in enumerate(lines) if l.startswith("## D")), len(lines))
    out = lines[:first]
    existing = {}
    directory = status / "decisions"
    if directory.is_dir():
        for p in sorted(directory.glob("*.md")):
            existing[p.stem] = read(p)
    changed_pages = set()
    count = 0

    i = first
    while i < len(lines):
        j = i + 1
        while j < len(lines) and not lines[j].startswith("## "):
            j += 1
        heading = lines[i]
        body = lines[i + 1:j]
        if not heading.startswith("## D"):
            out.extend(lines[i:j])
            i = j
            continue

        key = month_of(heading)
        marker = MARKER.fullmatch(body[0]) if len(body) == 1 else None
        if marker:
            page = existing.get(marker.group("key"), "")
            if heading.rstrip("\r\n") in [l.rstrip("\r\n") for l in lines_of(page)]:
                out.extend(lines[i:j])
                i = j
                continue

        page = existing.get(key, header(key))
        page_heading = heading if heading.endswith("\n") else heading + "\n"
        if page in existing.values() or key in existing:
            if page and not page.endswith("\n"):
                page += "\n"
        page_lines = lines_of(page + page_heading)
        page_anchor = anchors(page_lines)[len(page_lines) - 1]
        page += page_heading + rebase("".join(body))
        existing[key] = page
        changed_pages.add(key)
        out.append(page_heading)
        out.append(f"Full text: [decisions/{key}.md](decisions/{key}.md#{page_anchor})\n")
        count += 1
        i = j

    for key in sorted(changed_pages):
        write(directory / f"{key}.md", existing[key])
    result = "".join(out)
    if result != original:
        write(index, result)
    print(f"split_decisions: moved {count} decision section(s)")
    return count


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = ap.parse_args()
    split(args.root)


if __name__ == "__main__":
    main()
