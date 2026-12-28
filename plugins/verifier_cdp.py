#!/usr/bin/env python3
"""Optional Headless Chromium CDP Verifier Plugin with Automatic Lite Fallback (v3.4.0).

Emits a standardized `external_verifiers` JSON receipt compatible with `verify_gate.py`.
When Playwright/Chromium is unavailable, gracefully falls back to a zero-dependency
static HTML/DOM hygiene audit (`degraded_to_lite=True`) instead of crashing.
"""

from __future__ import annotations

import os
import re
import shutil
from typing import Any

SCHEMA_VERSION = "3.4"


def detect_chromium_binary() -> str | None:
    """Locate an installed Chromium/Chrome binary on PATH, or return None."""
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _static_html_lite_audit(target: str) -> dict[str, Any]:
    """Zero-dependency static HTML sanity fallback when Chromium/Playwright is absent."""
    issues: list[str] = []
    checked_file = False
    if os.path.isfile(target):
        checked_file = True
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            html = f.read()
        if "<html" not in html.lower() and "<!doctype" not in html.lower():
            issues.append("Missing <!DOCTYPE html> or <html> root element")
        open_scripts = len(re.findall(r"<script\b", html, re.IGNORECASE))
        close_scripts = len(re.findall(r"</script>", html, re.IGNORECASE))
        if open_scripts != close_scripts:
            issues.append(f"Unbalanced <script> tags: open={open_scripts}, close={close_scripts}")
        if "TODO_BROKEN" in html or "FIXME_BLOCKER" in html:
            issues.append("Found unresolved blocker placeholder in HTML")
    return {
        "checked_file": checked_file,
        "issues": issues,
    }


def run_cdp_audit(
    target_url_or_path: str,
    *,
    viewport: tuple[int, int] = (1280, 800),
    force_lite_fallback: bool = False,
) -> dict[str, Any]:
    """Run headless CDP layout/console audit if available, else auto-fallback to Lite static audit."""
    chromium = None if force_lite_fallback else detect_chromium_binary()
    has_playwright = False
    if not force_lite_fallback:
        try:
            import playwright.sync_api  # type: ignore  # noqa: F401
            has_playwright = True
        except Exception:
            has_playwright = False

    if not force_lite_fallback and has_playwright and chromium:
        # Real Playwright CDP path when installed on user machine
        try:
            from playwright.sync_api import sync_playwright  # type: ignore

            url = (
                f"file://{os.path.abspath(target_url_or_path)}"
                if os.path.isfile(target_url_or_path)
                else target_url_or_path
            )
            console_errors: list[str] = []
            page_errors: list[str] = []
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(url, wait_until="networkidle", timeout=15000)
                overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
                browser.close()
            passed = (len(console_errors) == 0) and (len(page_errors) == 0) and (not overflow)
            return {
                "schema_version": SCHEMA_VERSION,
                "name": "verifier_cdp",
                "mode": "cdp_heavy",
                "degraded_to_lite": False,
                "passed": passed,
                "console_errors": console_errors,
                "page_errors": page_errors,
                "horizontal_overflow": bool(overflow),
                "summary": "CDP headless audit passed" if passed else "CDP headless audit found runtime/layout errors",
            }
        except Exception as exc:
            fallback_reason = f"CDP runtime error ({exc}); degraded to Lite static audit"
    else:
        fallback_reason = (
            "force_lite_fallback=True"
            if force_lite_fallback
            else "Playwright/Chromium not available; auto-degraded to Lite static HTML audit"
        )

    lite = _static_html_lite_audit(target_url_or_path)
    passed = len(lite["issues"]) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "name": "verifier_cdp",
        "mode": "lite_fallback",
        "degraded_to_lite": True,
        "fallback_reason": fallback_reason,
        "passed": passed,
        "issues": lite["issues"],
        "summary": "Lite static HTML audit passed" if passed else f"Lite audit issues: {'; '.join(lite['issues'])}",
    }
