"""Independent end-to-end acceptance harness. Writes only temporary projects."""
import json
import os
import sys
import subprocess
import tempfile
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from ledger_runtime import LedgerRuntime
from recovery_engine import save_brick_checkpoint
from replay_engine import compare_replay_with_state
from scheduler import save_plan


def long_run(project):
    start = time.monotonic()
    rt = LedgerRuntime(project)
    progress = ("READY", "RUNNING", "VERIFYING", "COMMIT_ALLOWED", "COMMITTED")
    for i in range(100):
        bid = f"T{i:04}"
        if i % 10 == 0:
            rt = LedgerRuntime(project)
        for before, after in zip(progress, progress[1:]):
            rt.transition(bid, before, after, idempotency_key=bid + after,
                          payload={"result": "任务结果" * 25})
        if i % 10 == 9:
            (project / "release/state").write_text(bid)
            save_brick_checkpoint(project, bid)
    assert rt.verify_chain() == (True, 410, "OK")
    assert compare_replay_with_state(project)["matches"]
    return round(time.monotonic() - start, 3)


def stdio(project, calls):
    env = {k: v for k, v in os.environ.items() if not k.startswith("B2B_")}
    env.update(B2B_OFFLINE="1", B2B_PROJECT_ROOT=str(project), PYTHONUTF8="1",
               B2B_MCP_VERIFIERS_JSON=json.dumps({"version": [sys.executable, "--version"]}))
    requests = [{"jsonrpc":"2.0", "id":0, "method":"initialize"}]
    for name, args in calls:
        requests.append({"jsonrpc":"2.0", "id":len(requests), "method":"tools/call",
                         "params":{"name":"b2b_"+name, "arguments":dict(project_root=str(project), **args)}})
    p = subprocess.run([sys.executable, "-B", str(ROOT/"integrations/mcp_server.py")],
                       input="".join(json.dumps(req)+"\n" for req in requests),
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=90, check=True)
    replies = [json.loads(row) for row in p.stdout.splitlines()]
    assert [r["id"] for r in replies] == list(range(len(requests)))
    output = []
    for r in replies[1:]:
        assert "result" in r and not r["result"]["isError"], r
        output.append(json.loads(r["result"]["content"][0]["text"]))
    return output


def mcp_session(project):
    project.mkdir()
    (project/"release").mkdir()
    doc = project/"release/sample.txt"
    doc.write_text("accepted")
    def move(a, b, **extra):
        return "transition", dict(brick_id="A", from_state=a, to_state=b, **extra)
    start = move("READY", "RUNNING", idempotency_key="A:start")
    first = stdio(project, [start, move("RUNNING", "VERIFYING"),
                            ("verify", dict(brick_id="A", files=["release/sample.txt"], verifier_id="version")),
                            move("VERIFYING", "COMMIT_ALLOWED"),
                            move("COMMIT_ALLOWED", "COMMITTED", interrupt_before=["COMMITTED"])])
    assert first[2]["commit_allowed"] and first[2]["cmd_result"]["returncode"] == 0
    assert first[4]["gate_paused"]
    second = stdio(project, [start, move("COMMIT_ALLOWED", "COMMITTED", approved=True),
                             ("checkpoint", {"brick_id":"A"}),
                             ("handoff", {"next_brick_id":"B", "dep_bricks":["A"]})])
    assert second[0]["deduplicated"] and second[1]["state_to"] == "COMMITTED"
    assert second[2]["ok"] and second[3]["next_brick_id"] == "B"
    doc.write_text("uncommitted changes")
    last = stdio(project, [("recover", {"target_brick":"A", "apply_rollback":True}),
                           ("replay", {"compare_live":True}), ("status", {})])
    assert last[0]["rolled_back"] and last[1]["matches"] and last[2]["projection_consistent"]
    assert doc.read_text() == "accepted"


def lease_race(project):
    rt = LedgerRuntime(project)
    save_plan(str(project), {"bricks":[{"id":bid, "deps":[], "owned_paths":["data/shared.txt"]}
                                      for bid in ("A","B")]})
    def run(i):
        return stdio(project, [("claim", {"brick_id":"AB"[i%2], "worker_id":f"w{i}"})])[0]
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(run, range(8)))
    granted = [r["worker_id"] for r in answers if r["granted"]]
    assert len(granted) == 1 and all(r["granted"] or r["held_by"] == granted[0] for r in answers)
    assert rt.verify_chain()[1] == 1 and rt.projection_consistent()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without Python optimization so acceptance assertions are enabled.")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        mcp_session(root/"stdio")
        lease_race(root/"leases")
        seconds = long_run(root/"long")
        print(json.dumps(dict(stdio_sessions=3, lease_workers=8, grants=1, bricks=100,
                              events=410, checkpoints=10, reopen_count=10, seconds=seconds)))
