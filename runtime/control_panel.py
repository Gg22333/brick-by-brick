#!/usr/bin/env python3
"""
brick-by-brick Local Web Control Panel (Zero External Dependencies — Python 3.10+ stdlib).

Security & architectural invariants:
- Binds STRICTLY to 127.0.0.1 (never 0.0.0.0 or LAN interfaces).
- Generates a fresh 32-byte cryptographic session token (`X-B2B-Token`) per server start
  and validates both Host and Origin headers on every POST mutation to prevent CSRF and
  DNS-rebinding attacks.
- Allows modifying ONLY explicitly allowlisted runtime preferences (update check opt-in/out,
  .b2b/config.json profile, dynamic vs custom usage log cap, MCP toolset recommendation).
- NEVER modifies B2B_ORIGIN.md, .b2b/events.jsonl, acceptance contracts, or GlobalMemoryStore,
  and NEVER executes arbitrary shell commands.
"""

from __future__ import annotations

import hmac
import http.server
import json
import os
import secrets
import socketserver
from gate_state import atomic_json
from profile_config import PROFILES, CONFIG_VERSION, config_lock, read_config_for_update, resolve_effective_modules
import threading
import webbrowser
from pathlib import Path
from typing import Any

from field_report import (
    USAGE_ENV_CEILING,
    USAGE_MIN_BYTES,
    build_field_report_data,
    export_field_report,
    resolve_dynamic_usage_cap_bytes,
)
from skill_audit import audit_environment_and_skills
from charter_bundle import get_active_charter_summary
from update_check import (
    CURRENT_VERSION,
    check_for_updates,
    get_passive_update_notice,
    is_auto_update_enabled,
    set_auto_update_enabled,
)

ALLOWED_PROFILES = ("lite", "standard", "pro")
ALLOWED_TOOLSETS = ("core", "full")
_CONFIG_LOCK = threading.Lock()


def _load_project_config(project_root: Path) -> dict[str, Any]:
    cfg_path = project_root / ".b2b" / "config.json"
    if not cfg_path.is_file():
        return {"profile": "standard", "mcp_default_toolset": "full", "usage_cap_mode": "dynamic"}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"profile": "standard", "mcp_default_toolset": "full", "usage_cap_mode": "dynamic"}


def _save_project_config(project_root: Path, updates: dict[str, Any]) -> dict[str, Any]:
    """Atomically update ONLY allowlisted preference fields in .b2b/config.json."""
    if not isinstance(updates, dict) or set(updates) - {"profile", "mcp_default_toolset", "usage_cap_mode", "usage_max_bytes"}:
        raise ValueError("Unsupported configuration fields")
    if "usage_max_bytes" in updates and updates.get("usage_cap_mode") != "custom":
        raise ValueError("usage_max_bytes requires custom mode")
    with _CONFIG_LOCK, config_lock(project_root):
        cfg = read_config_for_update(project_root)
        if "profile" in updates:
            prof = str(updates["profile"]).strip().lower()
            if prof not in ALLOWED_PROFILES:
                raise ValueError(f"Invalid profile: {prof}")
            if cfg.get("profile") != prof:
                modules = dict(PROFILES[prof])
                cfg.update(profile=prof, config_version=CONFIG_VERSION, requested_modules=modules,
                           **resolve_effective_modules(modules))
        if "mcp_default_toolset" in updates:
            ts = str(updates["mcp_default_toolset"]).strip().lower()
            if ts not in ALLOWED_TOOLSETS:
                raise ValueError(f"Invalid toolset: {ts}")
            cfg["mcp_default_toolset"] = ts
        if "usage_cap_mode" in updates:
            mode = str(updates["usage_cap_mode"]).strip().lower()
            if mode == "dynamic":
                cfg["usage_cap_mode"] = "dynamic"
                cfg.pop("usage_max_bytes", None)
            elif mode == "custom":
                raw_bytes = updates.get("usage_max_bytes", cfg.get("usage_max_bytes", 2 * 1024 * 1024))
                if type(raw_bytes) is not int or not USAGE_MIN_BYTES <= raw_bytes <= USAGE_ENV_CEILING:
                    raise ValueError("Invalid usage_max_bytes")
                cfg["usage_cap_mode"] = "custom"
                cfg["usage_max_bytes"] = raw_bytes
            else:
                raise ValueError(f"Invalid usage_cap_mode: {mode}")

        cfg_path = project_root / ".b2b" / "config.json"
        atomic_json(cfg_path, cfg)
        return cfg


def build_panel_state(
    project_root: str,
    skills_dirs: list[str] | None = None,
    cache_dir: str | None = None,
) -> dict[str, Any]:
    root = Path(project_root).resolve()
    cfg = _load_project_config(root)
    cap_bytes, cap_mode = resolve_dynamic_usage_cap_bytes(root)
    report_data = build_field_report_data(str(root))
    audit = audit_environment_and_skills(str(root), skills_dirs=skills_dirs)
    passive = get_passive_update_notice(cache_dir=cache_dir, spawn_background=False)
    return {
        "ok": True,
        "b2b_version": CURRENT_VERSION,
        "project_name_redacted": "local",
        "config": cfg,
        "usage_cap": {"bytes": cap_bytes, "mode": cap_mode},
        "update": {
            "auto_check_enabled": is_auto_update_enabled(cache_dir=cache_dir),
            "passive_notice": passive,
        },
        "field_summary": {
            "evidence_level": report_data["evidence_level"],
            "ledger": report_data["ledger"],
            "verification": report_data["verification"],
            "guard_signals": report_data["guard_signals"],
            "mcp_usage": {
                "calls_total": report_data["mcp_usage"]["calls_total"],
                "errors_total": report_data["mcp_usage"]["errors_total"],
                "unique_tools_used": report_data["mcp_usage"]["unique_tools_used"],
            },
        },
        "audit": audit,
        "active_charter": get_active_charter_summary(str(root)),
    }


def render_control_panel_html(session_token: str) -> str:
    """Return self-contained bilingual local control panel HTML (zero external CDN calls)."""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>brick-by-brick Local Control Panel</title>
  <style>
    :root {{
      --bg: #0b0e14; --card: #121722; --border: rgba(255,255,255,.09);
      --text: #eef2f8; --muted: #9aa6ba; --accent: #f2a65a;
      --ok: #4fd1a5; --warn: #f6c177; --danger: #f38ba8; --code: #0d1118;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; background: var(--bg); color: var(--text); line-height: 1.55; }}
    header {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 16px 24px; border-bottom: 1px solid var(--border); background: rgba(18,23,34,.92); position: sticky; top: 0; z-index: 10; }}
    .brand {{ font-weight: 700; font-size: 16px; display: flex; align-items: center; gap: 10px; }}
    .pill {{ font-size: 12px; padding: 2px 9px; border-radius: 999px; border: 1px solid var(--border); color: var(--muted); }}
    .pill.ok {{ color: var(--ok); border-color: rgba(79,209,165,.35); }}
    .pill.warn {{ color: var(--warn); border-color: rgba(246,193,119,.35); }}
    .pill.high {{ color: var(--danger); border-color: rgba(243,139,168,.45); }}
    main {{ max-width: 1120px; margin: 22px auto; padding: 0 20px 48px; display: grid; gap: 18px; }}
    .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 18px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; }}
    .card h2 {{ margin: 0 0 8px; font-size: 16px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
    .sub {{ margin: 0 0 14px; font-size: 13px; color: var(--muted); }}
    .row {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 0; border-top: 1px solid var(--border); flex-wrap: wrap; }}
    .row:first-of-type {{ border-top: 0; }}
    button {{ cursor: pointer; border-radius: 9px; border: 1px solid var(--border); background: #1a2130; color: var(--text); padding: 7px 13px; font-size: 13px; font-weight: 600; }}
    button.primary {{ background: var(--accent); color: #16120d; border-color: transparent; }}
    button:hover {{ filter: brightness(1.08); }}
    select, input[type="number"] {{ background: var(--code); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 6px 10px; font-size: 13px; }}
    pre {{ background: var(--code); border: 1px solid var(--border); border-radius: 10px; padding: 12px; font-size: 12px; overflow-x: auto; max-height: 260px; white-space: pre-wrap; margin: 10px 0 0; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; margin-top: 8px; }}
    .kpi {{ background: var(--code); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }}
    .kpi .v {{ font-size: 20px; font-weight: 700; }}
    .kpi .l {{ font-size: 11.5px; color: var(--muted); }}
    .finding {{ padding: 10px 12px; border-radius: 10px; background: var(--code); border: 1px solid var(--border); margin-top: 8px; font-size: 12.5px; }}
    .toast {{ position: fixed; bottom: 20px; right: 20px; background: #1d2638; border: 1px solid var(--accent); color: var(--text); padding: 10px 14px; border-radius: 10px; font-size: 13px; display: none; }}
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span>brick-by-brick</span>
      <span class="pill" id="verPill">v{CURRENT_VERSION}</span>
      <span class="pill ok">127.0.0.1 Local Only</span>
    </div>
    <div style="display:flex;gap:8px;align-items:center;">
      <button id="refreshBtn" type="button">刷新状态</button>
      <button id="langBtn" type="button">EN</button>
    </div>
  </header>

  <main>
    <section class="grid-2">
      <div class="card">
        <h2><span data-i18n="t_update">版本更新与离线控制</span><span class="pill" id="updateBadge">--</span></h2>
        <p class="sub" data-i18n="d_update">默认非阻塞检查 24h 缓存，永不自动下载或覆盖；可随时一键关闭。</p>
        <div class="row">
          <span data-i18n="l_auto">自动被动更新检查</span>
          <button id="toggleAutoBtn" type="button">--</button>
        </div>
        <div class="row">
          <span data-i18n="l_manual">手动查看跨版本差异</span>
          <button id="checkNowBtn" class="primary" type="button" data-i18n="b_check">立即检查</button>
        </div>
        <pre id="updateOut">Loading...</pre>
      </div>

      <div class="card">
        <h2><span data-i18n="t_cfg">运行配置与动态上限</span><span class="pill" id="capBadge">--</span></h2>
        <p class="sub" data-i18n="d_cfg">仅修改 .b2b/config.json 白名单偏好，绝不触碰 Origin 或账本。</p>
        <div class="row">
          <label for="profileSel" data-i18n="l_prof">运行档位 (Profile)</label>
          <select id="profileSel">
            <option value="lite">lite (纯确定性)</option>
            <option value="standard">standard (平衡)</option>
            <option value="pro">pro (完整能力)</option>
          </select>
        </div>
        <div class="row">
          <label for="toolsetSel" data-i18n="l_ts">MCP 默认工具集</label>
          <select id="toolsetSel">
            <option value="full">full (全部工具)</option>
            <option value="core">core (13 核心工具 · -76.6% schema)</option>
          </select>
        </div>
        <div class="row">
          <label for="capSel" data-i18n="l_cap">日志容量上限策略</label>
          <select id="capSel">
            <option value="dynamic">dynamic (按磁盘与账本自适应)</option>
            <option value="custom">custom (自定义 MiB)</option>
          </select>
          <input id="capMib" type="number" min="0.25" step="0.25" max="50" value="2" style="width:72px;display:none;" />
        </div>
        <div class="row">
          <span style="font-size:12px;color:var(--muted);" id="mcpCmdHint">b2b-mcp --toolset full</span>
          <button id="saveCfgBtn" class="primary" type="button" data-i18n="b_save">保存配置</button>
        </div>
      </div>
    </section>

    <section class="card">
      <h2><span data-i18n="t_audit">环境体检 &amp; 外部 Skill 兼容性 / 安全扫描</span><span class="pill" id="auditBadge">--</span></h2>
      <p class="sub" data-i18n="d_audit">纯只读静态扫描已安装的外部 Skill（绝不执行或修改他人代码），检测命令冲突、符号链接逃逸、账本篡改引用与硬编码密钥。</p>
      <div class="row">
        <span id="envSummary" style="font-size:13px;color:var(--muted);">--</span>
        <button id="runAuditBtn" class="primary" type="button" data-i18n="b_audit">重新扫描环境</button>
      </div>
      <div id="auditList"></div>
    </section>

    <section class="card">
      <h2><span data-i18n="t_rep">现场观测 &amp; 脱敏实测报告预览</span><span class="pill" id="evBadge">--</span></h2>
      <p class="sub" data-i18n="d_rep">纯白名单统计（零源码、零路径、零密钥、绝不自动上传），预览确认后再复制提交。</p>
      <div class="kpi-grid" id="kpiGrid"></div>
      <div class="row" style="margin-top:12px;">
        <button id="exportRepBtn" class="primary" type="button" data-i18n="b_export">生成并预览脱敏报告</button>
        <button id="copyRepBtn" type="button" data-i18n="b_copy">复制 Markdown</button>
      </div>
      <pre id="reportPreview" style="display:none;"></pre>
    </section>
  </main>

  <div class="toast" id="toast"></div>

  <script>
    const TOKEN = {json.dumps(session_token)};
    let lang = "zh";
    let state = null;
    const I18N_EN = {{
      t_update: "Update Discovery & Offline Control",
      d_update: "Non-blocking 24h cache by default; never auto-downloads or overwrites. Disable anytime.",
      l_auto: "Automatic passive update check",
      l_manual: "Inspect cumulative diff now",
      b_check: "Check Now",
      t_cfg: "Runtime Preferences & Dynamic Cap",
      d_cfg: "Updates allowlisted .b2b/config.json preferences only; never touches Origin or ledger.",
      l_prof: "Execution Profile",
      l_ts: "Default MCP Toolset",
      l_cap: "Usage Log Cap Strategy",
      b_save: "Save Preferences",
      t_audit: "Environment Health & Skill Compatibility / Security Audit",
      d_audit: "Read-only static scan of installed external skills (never executes or edits external code).",
      b_audit: "Re-scan Now",
      t_rep: "Field Telemetry & Redacted Report Preview",
      d_rep: "Allowlist-only aggregate metrics (zero code, paths, prompts, or secrets; never auto-uploaded).",
      b_export: "Generate & Preview Report",
      b_copy: "Copy Markdown",
    }};
    const I18N_ZH = {{}};
    document.querySelectorAll("[data-i18n]").forEach(el => I18N_ZH[el.dataset.i18n] = el.textContent);

    function toast(msg) {{
      const t = document.getElementById("toast");
      t.textContent = msg; t.style.display = "block";
      setTimeout(() => t.style.display = "none", 2400);
    }}

    async function api(path, body) {{
      const opts = body ? {{
        method: "POST",
        headers: {{ "Content-Type": "application/json", "X-B2B-Token": TOKEN }},
        body: JSON.stringify(body),
      }} : {{ method: "GET" }};
      const r = await fetch(path, opts);
      return await r.json();
    }}

    function renderState(s) {{
      state = s;
      document.getElementById("verPill").textContent = "v" + s.b2b_version;
      const autoOn = s.update.auto_check_enabled;
      const ub = document.getElementById("updateBadge");
      ub.textContent = autoOn ? (lang === "zh" ? "被动检查已开启" : "Auto Check ON") : (lang === "zh" ? "已关闭" : "Disabled");
      ub.className = "pill " + (autoOn ? "ok" : "warn");
      document.getElementById("toggleAutoBtn").textContent = autoOn ? (lang === "zh" ? "关闭自动检查" : "Disable") : (lang === "zh" ? "开启自动检查" : "Enable");
      document.getElementById("updateOut").textContent = JSON.stringify(s.update.passive_notice, null, 2);

      document.getElementById("profileSel").value = s.config.profile || "standard";
      document.getElementById("toolsetSel").value = s.config.mcp_default_toolset || "full";
      document.getElementById("capMib").value = (s.config.usage_max_bytes || 2097152) / 1048576;
      document.getElementById("capSel").value = s.config.usage_cap_mode || "dynamic";
      document.getElementById("capMib").style.display = (s.config.usage_cap_mode === "custom") ? "inline-block" : "none";
      document.getElementById("capBadge").textContent = s.usage_cap.mode + " · " + Math.round(s.usage_cap.bytes / 1024) + " KiB";
      document.getElementById("mcpCmdHint").textContent = "b2b-mcp --toolset " + (s.config.mcp_default_toolset || "full");

      renderAudit(s.audit);

      const fs = s.field_summary;
      document.getElementById("evBadge").textContent = fs.evidence_level;
      document.getElementById("kpiGrid").innerHTML = [
        [fs.ledger.bricks_total, lang === "zh" ? "砖块总数" : "Bricks"],
        [fs.verification.passed + "/" + fs.verification.runs, lang === "zh" ? "验证通过" : "Verify Pass"],
        [Object.values(fs.guard_signals || {{}}).reduce((a,b) => a + b, 0), lang === "zh" ? "护栏信号" : "Guard Signals"],
        [fs.mcp_usage.calls_total, lang === "zh" ? "MCP 调用" : "MCP Calls"],
      ].map(([v, l]) => `<div class="kpi"><div class="v">${{v}}</div><div class="l">${{l}}</div></div>`).join("");
    }}

    function renderAudit(a) {{
      const ab = document.getElementById("auditBadge");
      ab.textContent = a.overall_status;
      ab.className = "pill " + (a.overall_status === "OK" ? "ok" : a.overall_status === "HIGH_RISK" ? "high" : "warn");
      const env = a.environment;
      document.getElementById("envSummary").textContent =
        `Python ${{env.python_version}} · OS ${{env.os_family}} · SQLite ${{env.sqlite_available ? "OK" : "ERR"}} · Lock ${{env.active_task_lock ? "ACTIVE" : "NONE"}} · Skills Scanned: ${{a.skills_scanned_count}}`;
      const list = document.getElementById("auditList");
      if (!a.skills.length && !a.duplicate_skill_conflicts.length) {{
        list.innerHTML = `<div class="finding">${{lang === "zh" ? "未发现外部 Skill 冲突或安全风险信号。" : "No external skill conflicts or security findings detected."}}</div>`;
        return;
      }}
      let html = "";
      for (const dup of a.duplicate_skill_conflicts) {{
        html += `<div class="finding"><strong style="color:var(--warn)">[DUPLICATE]</strong> ${{dup.skill_name}} — ${{dup.locations.join(" | ")}}</div>`;
      }}
      for (const sk of a.skills) {{
        const color = sk.status === "HIGH_RISK" ? "var(--danger)" : sk.status === "WARN" ? "var(--warn)" : "var(--ok)";
        const details = sk.findings.map(f => `<div>• [${{f.severity}}] ${{f.rule_id}} (${{f.file}}:${{f.line}}): ${{f.message}}</div>`).join("");
        html += `<div class="finding"><strong style="color:${{color}}">[${{sk.status}}]</strong> ${{sk.skill_name}} (${{sk.files_scanned}} files)${{details}}</div>`;
      }}
      list.innerHTML = html;
    }}

    document.getElementById("capSel").addEventListener("change", (e) => {{
      document.getElementById("capMib").style.display = e.target.value === "custom" ? "inline-block" : "none";
    }});
    document.getElementById("toolsetSel").addEventListener("change", (e) => {{
      document.getElementById("mcpCmdHint").textContent = "b2b-mcp --toolset " + e.target.value;
    }});
    document.getElementById("refreshBtn").addEventListener("click", async () => renderState(await api("/api/state")));
    document.getElementById("toggleAutoBtn").addEventListener("click", async () => {{
      await api("/api/update-prefs", {{ auto_check_enabled: !state.update.auto_check_enabled }});
      renderState(await api("/api/state"));
      toast(lang === "zh" ? "已更新被动检查开关" : "Updated passive check preference");
    }});
    document.getElementById("checkNowBtn").addEventListener("click", async () => {{
      const res = await api("/api/update-prefs", {{ check_now: true }});
      document.getElementById("updateOut").textContent = JSON.stringify(res, null, 2);
      toast(lang === "zh" ? "已完成只读版本检查" : "Read-only update check complete");
    }});
    document.getElementById("saveCfgBtn").addEventListener("click", async () => {{
      const mode = document.getElementById("capSel").value;
      const body = {{
        profile: document.getElementById("profileSel").value,
        mcp_default_toolset: document.getElementById("toolsetSel").value,
        usage_cap_mode: mode,
      }};
      if (mode === "custom") body.usage_max_bytes = Number(document.getElementById("capMib").value || 2) * 1024 * 1024;
      await api("/api/config", body);
      renderState(await api("/api/state"));
      toast(lang === "zh" ? "配置已保存到 .b2b/config.json" : "Preferences saved");
    }});
    document.getElementById("runAuditBtn").addEventListener("click", async () => {{
      const res = await api("/api/audit-env", {{}});
      renderAudit(res);
      toast(lang === "zh" ? "环境与 Skill 扫描完成" : "Environment & skill audit finished");
    }});
    document.getElementById("exportRepBtn").addEventListener("click", async () => {{
      const res = await api("/api/export-report", {{}});
      const pre = document.getElementById("reportPreview");
      pre.style.display = "block";
      pre.textContent = res.markdown || "";
      toast(lang === "zh" ? "已生成脱敏报告预览" : "Redacted report generated");
    }});
    document.getElementById("copyRepBtn").addEventListener("click", async () => {{
      const txt = document.getElementById("reportPreview").textContent;
      if (txt) {{ await navigator.clipboard.writeText(txt); toast(lang === "zh" ? "已复制 Markdown" : "Copied"); }}
    }});
    document.getElementById("langBtn").addEventListener("click", () => {{
      lang = lang === "zh" ? "en" : "zh";
      document.getElementById("langBtn").textContent = lang === "zh" ? "EN" : "中文";
      const dict = lang === "zh" ? I18N_ZH : I18N_EN;
      document.querySelectorAll("[data-i18n]").forEach(el => {{ if (dict[el.dataset.i18n]) el.textContent = dict[el.dataset.i18n]; }});
      if (state) renderState(state);
    }});

    api("/api/state").then(renderState);
  </script>
</body>
</html>
"""


class ControlPanelServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        project_root: str,
        port: int = 0,
        skills_dirs: list[str] | None = None,
        cache_dir: str | None = None,
    ) -> None:
        self.project_root = str(Path(project_root).resolve())
        self.skills_dirs = skills_dirs
        self.cache_dir = cache_dir
        self.session_token = secrets.token_hex(32)
        super().__init__(("127.0.0.1", port), _ControlPanelHandler)
        self.bound_port = self.server_address[1]
        self.url = f"http://127.0.0.1:{self.bound_port}/"


class _ControlPanelHandler(http.server.BaseHTTPRequestHandler):
    server: ControlPanelServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep stdout/stderr completely quiet

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _check_local_security(self, require_token: bool) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        allowed_hosts = {f"127.0.0.1:{self.server.bound_port}", f"localhost:{self.server.bound_port}"}
        if host not in allowed_hosts:
            self._send_json(403, {"ok": False, "error": "INVALID_HOST"})
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and origin not in {f"http://{h}" for h in allowed_hosts}:
            self._send_json(403, {"ok": False, "error": "INVALID_ORIGIN"})
            return False
        if require_token:
            tok = (self.headers.get("X-B2B-Token") or "").strip()
            if not tok or not hmac.compare_digest(tok, self.server.session_token):
                self._send_json(403, {"ok": False, "error": "INVALID_TOKEN"})
                return False
        return True

    def do_GET(self) -> None:
        if not self._check_local_security(require_token=False):
            return
        if self.path == "/" or self.path.startswith("/?"):
            html = render_control_panel_html(self.server.session_token).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html)
            return
        if self.path == "/api/state":
            state = build_panel_state(
                self.server.project_root,
                skills_dirs=self.server.skills_dirs,
                cache_dir=self.server.cache_dir,
            )
            self._send_json(200, state)
            return
        self._send_json(404, {"ok": False, "error": "NOT_FOUND"})

    def do_POST(self) -> None:
        if not self._check_local_security(require_token=True):
            return
        length = int(self.headers.get("Content-Length") or "0")
        if length > 64 * 1024:
            self._send_json(413, {"ok": False, "error": "PAYLOAD_TOO_LARGE"})
            return
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(body, dict):
                raise ValueError("JSON object required")
        except Exception as exc:
            self._send_json(400, {"ok": False, "error": f"BAD_JSON: {exc}"})
            return

        try:
            if self.path == "/api/audit-env":
                res = audit_environment_and_skills(self.server.project_root, skills_dirs=self.server.skills_dirs)
                self._send_json(200, res)
                return
            if self.path == "/api/update-prefs":
                if "auto_check_enabled" in body:
                    res = set_auto_update_enabled(bool(body["auto_check_enabled"]), cache_dir=self.server.cache_dir)
                    self._send_json(200, res)
                    return
                if body.get("check_now"):
                    res = check_for_updates(cache_dir=self.server.cache_dir, use_cache=False)
                    self._send_json(200, res)
                    return
                self._send_json(400, {"ok": False, "error": "NO_ACTION"})
                return
            if self.path == "/api/config":
                cfg = _save_project_config(Path(self.server.project_root), body)
                self._send_json(200, {"ok": True, "config": cfg})
                return
            if self.path == "/api/export-report":
                res = export_field_report(self.server.project_root)
                md = Path(res["output_path"]).read_text(encoding="utf-8")
                self._send_json(200, {**res, "markdown": md})
                return
            self._send_json(404, {"ok": False, "error": "NOT_FOUND"})
        except Exception as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})


def run_control_panel(
    project_root: str,
    port: int = 0,
    skills_dirs: list[str] | None = None,
    open_browser: bool = True,
) -> int:
    srv = ControlPanelServer(project_root, port=port, skills_dirs=skills_dirs)
    print(json.dumps({
        "ok": True,
        "url": srv.url,
        "bind": "127.0.0.1",
        "note": "Local-only control panel running. Press Ctrl+C to stop.",
    }, ensure_ascii=False), flush=True)
    if open_browser:
        threading.Timer(0.25, lambda: webbrowser.open(srv.url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
