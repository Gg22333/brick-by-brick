#!/usr/bin/env python3
"""Heavy Armor Gate 2: Deterministic SHA-256 signer & verifier.

Supports both:
  - Directory mode: computes/verifies BASELINE_FINGERPRINT over release/
  - Single-file mode (--file): computes/verifies ORIGIN_SHA256 for B2B_ORIGIN.md
Exit 0 on sign/match, Exit 1 on mismatch or error.
"""

import argparse
import hashlib
import os
import sys


def hash_file(path: str) -> str:
    fh = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            fh.update(chunk)
    return fh.hexdigest()[:12]


def compute_dir_fingerprint(release_dir: str) -> tuple[str, int, str]:
    if not os.path.isdir(release_dir):
        raise FileNotFoundError(f"Release directory not found: {release_dir}")

    entries: list[tuple[str, int, str]] = []
    for root, dirs, files in os.walk(release_dir):
        dirs.sort()
        files.sort()
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, release_dir).replace("\\", "/")
            entries.append((rel, os.path.getsize(full), hash_file(full)))

    overall = hashlib.sha256()
    for rel, sz, digest in entries:
        overall.update(f"{rel}:{sz}:{digest}\n".encode("utf-8"))

    short_hash = overall.hexdigest()[:12]
    fp_line = f"files={len(entries)}; sha256={short_hash}"
    return fp_line, len(entries), short_hash


def main() -> int:
    parser = argparse.ArgumentParser(description="brick-by-brick SHA-256 signer & verifier")
    parser.add_argument("target", help="Path to release/ directory (or single file with --file)")
    parser.add_argument("--file", action="store_true", help="Sign/verify a single file (e.g., B2B_ORIGIN.md)")
    parser.add_argument("--verify", metavar="EXPECTED_SHA12", help="Verify against expected 12-char sha256")
    args = parser.parse_args()

    try:
        if args.file:
            if not os.path.isfile(args.target):
                raise FileNotFoundError(f"File not found: {args.target}")
            short_hash = hash_file(args.target)
            label = f"ORIGIN_SHA256: {short_hash}"
        else:
            fp_line, _, short_hash = compute_dir_fingerprint(args.target)
            label = f"BASELINE_FINGERPRINT: {fp_line}"
    except Exception as exc:
        print(f"FINGERPRINT: ERROR ({exc})")
        return 1

    if args.verify:
        expected = args.verify.strip()
        if short_hash == expected:
            print(f"FINGERPRINT: MATCH ({label})")
            return 0
        print(f"FINGERPRINT: MISMATCH (expected={expected}, actual={short_hash})")
        return 1

    print(label)
    return 0


if __name__ == "__main__":
    sys.exit(main())
