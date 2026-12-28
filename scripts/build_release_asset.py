#!/usr/bin/env python3
"""Build the zero-dependency release archive and SHA256SUMS.txt.

Uses only the Python standard library. The archive contains the repository
under a single top-level `brick-by-brick/` directory and excludes VCS,
runtime control, cache, temporary, and build-output files.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import tempfile
import zipfile


EXCLUDED_DIRS = {
    ".git",
    ".b2b",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "__pycache__",
    "cache",
    "snapshots",
    "control",
}
EXCLUDED_FILES = {".b2b.lock", ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = (".pyc", ".pyo", ".tmp", ".bak", ".swp", ".swo")
SAFE_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iter_release_files(root: str, output_dir: str):
    real_root = os.path.realpath(root)
    real_output = os.path.realpath(output_dir)
    for current, dirs, files in os.walk(real_root):
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in EXCLUDED_DIRS
            and os.path.realpath(os.path.join(current, d)) != real_output
        )
        for name in sorted(files):
            full = os.path.join(current, name)
            if name in EXCLUDED_FILES or name.endswith(EXCLUDED_SUFFIXES):
                continue
            rel = os.path.relpath(full, real_root).replace(os.sep, "/")
            yield full, f"brick-by-brick/{rel}"


def build_archive(root: str, tag: str, output_dir: str) -> tuple[str, str]:
    if not SAFE_TAG_RE.match(tag):
        raise ValueError(f"Invalid tag for release asset: {tag!r}")
    os.makedirs(output_dir, exist_ok=True)
    archive_name = f"brick-by-brick-{tag}-runtime.zip"
    archive_path = os.path.join(output_dir, archive_name)
    tmp_path = f"{archive_path}.tmp.{os.getpid()}"
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for full, arcname in iter_release_files(root, output_dir):
                info = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (os.stat(full).st_mode & 0xFFFF) << 16
                with open(full, "rb") as stream:
                    zf.writestr(info, stream.read())
        os.replace(tmp_path, archive_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    sums_path = os.path.join(output_dir, "SHA256SUMS.txt")
    sums_tmp = f"{sums_path}.tmp.{os.getpid()}"
    skill_path = os.path.join(os.path.abspath(root), "SKILL.md")
    lines = [f"{sha256_file(archive_path)}  {archive_name}"]
    if os.path.isfile(skill_path):
        lines.append(f"{sha256_file(skill_path)}  SKILL.md")
    with open(sums_tmp, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    os.replace(sums_tmp, sums_path)
    return archive_path, sums_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build brick-by-brick release assets")
    parser.add_argument("--tag", required=True, help="Release tag, for example v5.0.0")
    parser.add_argument("--output-dir", default="dist", help="Directory for zip and SHA256SUMS.txt")
    parser.add_argument(
        "--root",
        default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        help="Repository root (defaults to the parent of scripts/)",
    )
    args = parser.parse_args()
    archive_path, sums_path = build_archive(os.path.abspath(args.root), args.tag, os.path.abspath(args.output_dir))
    print(f"RELEASE_ARCHIVE={archive_path}")
    print(f"SHA256SUMS={sums_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

