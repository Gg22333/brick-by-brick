#!/usr/bin/env python3
"""OpenTelemetry GenAI/MCP JSONL Span Exporter & Pure-Stdlib SSE `b2b watch` (v4.0.0).

Zero-dependency observability layer:
- Exports OTel GenAI & MCP semantic-convention JSONL spans (`gen_ai.operation.name`,
  `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `mcp.tool.name`,
  `mcp.server.operation.duration`, W3C `_meta.traceparent`), compatible with Langfuse v3 /
  Dash0 / Grafana.
- Provides a local read-only `http.server.ThreadingHTTPServer` bound to `127.0.0.1` serving
  `/health`, `/snapshot` (JSON), and `/events` (`text/event-stream` SSE) for `b2b watch`.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def build_otel_span(
    *,
    operation_name: str,
    tool_name: str = "",
    input_tokens: int = 0,
    output_tokens: int = 0,
    duration_ms: float = 0.0,
    status: str = "OK",
    traceparent: str = "",
    attributes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct a single OTel GenAI/MCP semantic-convention span dict."""
    now_ns = int(time.time() * 1e9)
    dur_ns = max(0, int(float(duration_ms) * 1e6))
    seed = f"{operation_name}:{tool_name}:{now_ns}".encode("utf-8")
    digest = hashlib.sha256(seed).hexdigest()
    trace_id = digest[:32]
    span_id = digest[32:48]
    if traceparent and len(traceparent.split("-")) >= 3:
        parts = traceparent.split("-")
        if len(parts[1]) == 32:
            trace_id = parts[1]

    attrs: dict[str, Any] = {
        "gen_ai.operation.name": operation_name,
        "gen_ai.usage.input_tokens": int(input_tokens),
        "gen_ai.usage.output_tokens": int(output_tokens),
    }
    if tool_name:
        attrs["mcp.tool.name"] = tool_name
        attrs["mcp.server.operation.duration"] = round(float(duration_ms) / 1000.0, 6)
    if attributes:
        attrs.update(attributes)

    return {
        "schema_version": "4.0",
        "trace_id": trace_id,
        "span_id": span_id,
        "name": f"{operation_name}:{tool_name}" if tool_name else operation_name,
        "start_time_unix_nano": now_ns - dur_ns,
        "end_time_unix_nano": now_ns,
        "status": {"code": status},
        "attributes": attrs,
        "_meta": {"traceparent": traceparent or f"00-{trace_id}-{span_id}-01"},
    }


def export_otel_spans_jsonl(project_root: str, output_path: str) -> dict[str, Any]:
    """Convert `.b2b/events.jsonl` into OTel GenAI/MCP semantic JSONL spans."""
    root = os.path.abspath(project_root)
    events_path = os.path.join(root, ".b2b", "events.jsonl")
    out_abs = os.path.abspath(output_path)

    spans: list[dict[str, Any]] = []
    if os.path.isfile(events_path):
        with open(events_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                ev = json.loads(line)
                payload = ev.get("payload", {}) if isinstance(ev.get("payload"), dict) else {}
                spans.append(
                    build_otel_span(
                        operation_name=str(ev.get("event_type", "b2b.event")),
                        tool_name=str(payload.get("tool_name", f"b2b.{ev.get('brick_id') or 'runtime'}")),
                        input_tokens=int(payload.get("input_tokens", 0) or 0),
                        output_tokens=int(payload.get("output_tokens", 0) or 0),
                        duration_ms=float(payload.get("duration_ms", 1.0) or 1.0),
                        status="ERROR" if ev.get("state_to") == "FAILED" else "OK",
                        traceparent=str(payload.get("traceparent", "")),
                        attributes={"b2b.seq": ev.get("seq"), "b2b.brick_id": ev.get("brick_id")},
                    )
                )

    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    tmp = f"{out_abs}.otel.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for sp in spans:
            fh.write(json.dumps(sp, ensure_ascii=False) + "\n")
    os.replace(tmp, out_abs)
    return {"schema_version": "4.0", "spans_exported": len(spans), "output_path": out_abs}


def build_watch_snapshot(project_root: str) -> dict[str, Any]:
    """Read-only live observability snapshot for `b2b watch` (events, pheromone, antibodies, elites)."""
    root = os.path.abspath(project_root)
    b2b = os.path.join(root, ".b2b")

    event_count = 0
    last_event: dict[str, Any] | None = None
    events_path = os.path.join(b2b, "events.jsonl")
    if os.path.isfile(events_path):
        with open(events_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    event_count += 1
                    last_event = json.loads(line)

    def _read_json(name: str) -> dict[str, Any] | None:
        p = os.path.join(b2b, name)
        if not os.path.isfile(p):
            return None
        try:
            with open(p, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None

    pheromone = _read_json("pheromone_field.json")
    antibodies = _read_json("antibodies.json")
    elites = _read_json("elites_grid.json")

    return {
        "schema_version": "4.0",
        "project_root": root,
        "ts": time.time(),
        "events_count": event_count,
        "last_event_type": last_event.get("event_type") if isinstance(last_event, dict) else None,
        "pheromone_channels": pheromone.get("channels") if isinstance(pheromone, dict) else None,
        "antibodies_count": len(antibodies.get("rules", [])) if isinstance(antibodies, dict) else 0,
        "elites_occupied_niches": len(elites.get("cells", {})) if isinstance(elites, dict) else 0,
    }


def create_watch_server(
    project_root: str,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> ThreadingHTTPServer:
    """Create a local read-only SSE HTTP server for `b2b watch` (caller calls serve_forever/shutdown)."""
    root = os.path.abspath(project_root)

    class _WatchHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # silence noisy stderr logs in tests/CLI

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                body = json.dumps({"status": "ok", "schema_version": "4.0"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if self.path == "/snapshot":
                body = json.dumps(build_watch_snapshot(root), ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if self.path.startswith("/events"):
                payload = json.dumps(build_watch_snapshot(root), ensure_ascii=False)
                sse_chunk = f"event: snapshot\ndata: {payload}\n\n".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(sse_chunk)))
                self.end_headers()
                self.wfile.write(sse_chunk)
                return

            self.send_response(404)
            self.end_headers()

    return ThreadingHTTPServer((host, int(port)), _WatchHandler)
