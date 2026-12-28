#!/usr/bin/env python3
"""Heavy Armor Gate 1: Pre-END release integrity, leak, UTF-8, syntax & link checker.

Zero third-party dependencies (Python 3 stdlib only; optionally invokes `node --check`
for .js files if Node.js is present in PATH).
Exit 0 on PASS, Exit 1 on FAIL.
"""

import argparse
import ast
from html.parser import HTMLParser
import json
import os
import re
import shutil
import subprocess
import sys

FORBIDDEN_NAMES = {
    "B2B_ORIGIN.md",
    "B2B_STATE.md",
    "B2B_INDEX.md",
    ".b2b.lock",
    ".DS_Store",
    "Thumbs.db",
}
FORBIDDEN_DIRS = {"__pycache__", ".pytest_cache", "cache", "snapshots", "control", ".b2b"}
FORBIDDEN_EXTS = {".pyc", ".pyo", ".tmp", ".bak", ".swp"}
TEXT_EXTS = {".md", ".txt", ".py", ".json", ".html", ".htm", ".css", ".js", ".csv", ".yaml", ".yml"}
HTML_CRITICAL_TAGS = {"html", "head", "body", "script", "style"}


class _HTMLBalanceChecker(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.counts = {t: 0 for t in HTML_CRITICAL_TAGS}

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in self.counts:
            self.counts[t] += 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.counts:
            self.counts[t] -= 1


def check_release(release_dir: str, allow_empty: bool = False) -> tuple[list[str], int, bool]:
    errors: list[str] = []
    if not os.path.isdir(release_dir):
        return [f"Release directory not found: {release_dir}"], 0, False

    node_bin = shutil.which("node")
    file_count = 0

    for root, dirs, files in os.walk(release_dir):
        for d in list(dirs):
            if d in FORBIDDEN_DIRS:
                errors.append(
                    f"Forbidden directory leaked into release: {os.path.relpath(os.path.join(root, d), release_dir)}"
                )
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, release_dir)
            file_count += 1

            if fn in FORBIDDEN_NAMES:
                errors.append(f"Forbidden control/lock file leaked: {rel}")
            _, ext = os.path.splitext(fn)
            ext_l = ext.lower()
            if ext_l in FORBIDDEN_EXTS:
                errors.append(f"Forbidden scratch extension leaked: {rel}")

            sz = os.path.getsize(full)
            if sz == 0 and not allow_empty:
                errors.append(f"Empty file detected (0 bytes): {rel}")

            if ext_l in TEXT_EXTS:
                try:
                    with open(full, "r", encoding="utf-8") as f:
                        content = f.read()
                except UnicodeDecodeError as exc:
                    errors.append(f"Invalid UTF-8 in {rel}: {exc}")
                    continue

                if ext_l == ".json":
                    try:
                        json.loads(content)
                    except Exception as exc:
                        errors.append(f"Invalid JSON in {rel}: {exc}")
                elif ext_l == ".py":
                    try:
                        ast.parse(content, filename=rel)
                    except SyntaxError as exc:
                        errors.append(f"Python syntax error in {rel}: {exc}")
                elif ext_l in {".html", ".htm"}:
                    checker = _HTMLBalanceChecker()
                    try:
                        checker.feed(content)
                        checker.close()
                        unbalanced = [f"<{t}>({c:+d})" for t, c in checker.counts.items() if c != 0]
                        if unbalanced:
                            errors.append(f"Unbalanced critical HTML tags in {rel}: {', '.join(unbalanced)}")
                    except Exception as exc:
                        errors.append(f"HTML parse error in {rel}: {exc}")
                elif ext_l == ".js" and node_bin:
                    res = subprocess.run([node_bin, "--check", full], capture_output=True, text=True)
                    if res.returncode != 0:
                        msg = (res.stderr or res.stdout).strip().splitlines()[0] if (res.stderr or res.stdout) else "syntax error"
                        errors.append(f"JavaScript syntax error in {rel}: {msg}")
                elif ext_l == ".md":
                    for target in re.findall(r"\]\(([^)#\s]+)\)", content):
                        if target.startswith(("http://", "https://", "mailto:", "#")):
                            continue
                        resolved = os.path.normpath(os.path.join(os.path.dirname(full), target))
                        if not os.path.exists(resolved):
                            errors.append(f"Broken relative Markdown link in {rel}: {target}")

    if file_count == 0:
        errors.append("Release directory contains 0 files.")
    return errors, file_count, bool(node_bin)


def main() -> int:
    parser = argparse.ArgumentParser(description="brick-by-brick Pre-END verification gate")
    parser.add_argument("release_dir", help="Path to clean release/ directory")
    parser.add_argument("--allow-empty", action="store_true", help="Allow 0-byte files")
    args = parser.parse_args()

    errors, total_files, has_node = check_release(args.release_dir, allow_empty=args.allow_empty)
    if errors:
        print(f"PRE_END_CHECK: FAIL ({len(errors)} issue(s))")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(f"PRE_END_CHECK: PASS (files={total_files}, leaks=0, utf8_errors=0, syntax_errors=0, node_js_check={has_node})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
