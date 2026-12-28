#!/usr/bin/env python3
"""Heavy Armor Gate 3: Active Origin Recall, Tamper Check & Code Ban Auditor.

1. Verifies read-only B2B_ORIGIN.md against ORIGIN_SHA256 in B2B_STATE.md.
2. With --scan-release <dir>, extracts any `FORBID_REGEX: <pattern>` rules from
   IMMUTABLE_ANCHORS and scans all text files in release/ for actual violations.
Outputs the compact 3-line ALIGNED / DRIFT / ACTION report.
Exit 0 if aligned, Exit 1 if tamper or code drift is detected.
"""

import argparse
import hashlib
import os
import re
import sys

SCAN_EXTS = {".html", ".htm", ".js", ".css", ".py", ".json", ".md", ".txt", ".yaml", ".yml"}


def sha12(path: str) -> str:
    fh = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            fh.update(chunk)
    return fh.hexdigest()[:12]


def parse_section(md_text: str, heading: str) -> list[str]:
    pattern = rf"^##\s+{re.escape(heading)}[^\n]*\n(.*?)(?=^##\s+|\Z)"
    m = re.search(pattern, md_text, flags=re.MULTILINE | re.DOTALL)
    if not m:
        return []
    lines = []
    for raw in m.group(1).splitlines():
        s = raw.strip()
        if s.startswith("- "):
            item = s[2:].strip()
            if item and item.upper() != "NONE":
                lines.append(item)
    return lines


def extract_origin_sha(state_text: str) -> str | None:
    m = re.search(r"^-\s*ORIGIN_SHA256:\s*([0-9a-fA-F]{12})\b", state_text, flags=re.MULTILINE)
    return m.group(1).lower() if m else None


def scan_release_bans(release_dir: str, anchors: list[str]) -> list[str]:
    patterns: list[re.Pattern] = []
    for a in anchors:
        m = re.search(r"FORBID_REGEX:\s*(.+)$", a)
        if m:
            patterns.append(re.compile(m.group(1).strip()))
    if not patterns:
        return []

    violations: list[str] = []
    for root, _, files in os.walk(release_dir):
        for fn in sorted(files):
            if os.path.splitext(fn)[1].lower() not in SCAN_EXTS:
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, release_dir).replace("\\", "/")
            try:
                with open(full, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
            except OSError:
                continue
            for pat in patterns:
                hit = pat.search(txt)
                if hit:
                    violations.append(f"{rel} matched /{pat.pattern}/ ({hit.group(0)!r})")
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description="brick-by-brick Active Origin Recall & drift auditor")
    parser.add_argument("origin_md", help="Path to read-only B2B_ORIGIN.md")
    parser.add_argument("state_md", help="Path to rolling B2B_STATE.md (or comparison index)")
    parser.add_argument("--scan-release", metavar="RELEASE_DIR", help="Scan release/ for FORBID_REGEX violations")
    args = parser.parse_args()

    with open(args.origin_md, "r", encoding="utf-8") as f:
        origin_txt = f.read()
    with open(args.state_md, "r", encoding="utf-8") as f:
        state_txt = f.read()

    actual_sha = sha12(args.origin_md)
    recorded_sha = extract_origin_sha(state_txt)
    origin_imm = parse_section(origin_txt, "IMMUTABLE_ANCHORS")

    if recorded_sha is not None and actual_sha != recorded_sha:
        print(f"ALIGNED: 0/{len(origin_imm)} (ORIGIN_SHA256 tamper detected)")
        print(f"DRIFT: B2B_ORIGIN.md sha256={actual_sha} != B2B_STATE.md ORIGIN_SHA256={recorded_sha}")
        print("ACTION: halt immediately and restore original B2B_ORIGIN.md from user backup")
        return 1

    if args.scan_release:
        violations = scan_release_bans(args.scan_release, origin_imm)
        if violations:
            print(f"ALIGNED: ORIGIN_SHA256={actual_sha} intact, but release/ violated FORBID_REGEX")
            print(f"DRIFT: {'; '.join(violations[:5])}")
            print("ACTION: rollback to COMMITTED or remove forbidden pattern before END")
            return 1

    if recorded_sha is not None:
        print(f"ALIGNED: {len(origin_imm)}/{len(origin_imm)} IMMUTABLE_ANCHORS intact (ORIGIN_SHA256={actual_sha} verified)")
        print("DRIFT: NONE")
        print("ACTION: keep")
        return 0

    curr_imm = parse_section(state_txt, "IMMUTABLE_ANCHORS")
    base_set, curr_set = set(origin_imm), set(curr_imm)
    aligned = sorted(base_set & curr_set)
    missing = sorted(base_set - curr_set)
    added = sorted(curr_set - base_set)

    if not missing and not added:
        print(f"ALIGNED: {len(aligned)}/{len(origin_imm)} IMMUTABLE_ANCHORS intact")
        print("DRIFT: NONE")
        print("ACTION: keep")
        return 0

    drift_parts = []
    if missing:
        drift_parts.append("missing/mutated=" + " | ".join(missing))
    if added:
        drift_parts.append("unexpected_added=" + " | ".join(added))
    print(f"ALIGNED: {len(aligned)}/{len(origin_imm)} IMMUTABLE_ANCHORS intact")
    print(f"DRIFT: {'; '.join(drift_parts)}")
    print("ACTION: correct anchor or rollback to COMMITTED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
