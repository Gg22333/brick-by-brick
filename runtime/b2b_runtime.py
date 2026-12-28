import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger_runtime import LedgerRuntime
from verify_gate import verify_brick
from recovery_engine import recover_project, save_brick_checkpoint
from context_gateway import build_handoff_package


def main():
    p = argparse.ArgumentParser(prog="b2b_runtime")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ev = sub.add_parser("event")
    p_ev.add_argument("root")
    p_ev.add_argument("--type", required=True)
    p_ev.add_argument("--brick", default="T01")
    p_ev.add_argument("--from-state", default="")
    p_ev.add_argument("--to-state", default="")
    p_ev.add_argument("--idempotency-key", default=None)

    p_tr = sub.add_parser("transition")
    p_tr.add_argument("root")
    p_tr.add_argument("--brick", required=True)
    p_tr.add_argument("--from-state", required=True)
    p_tr.add_argument("--to-state", required=True)
    p_tr.add_argument("--idempotency-key", default=None)
    p_tr.add_argument("--interrupt-before", nargs="*", default=None)
    p_tr.add_argument("--approved", action="store_true")

    p_rb = sub.add_parser("rebuild")
    p_rb.add_argument("root")

    p_vf = sub.add_parser("verify")
    p_vf.add_argument("root")
    p_vf.add_argument("--brick", required=True)
    p_vf.add_argument("--files", nargs="+", required=True)
    p_vf.add_argument("--forbid-regex", default=None)
    p_vf.add_argument("--check-cmd", default=None)
    p_vf.add_argument("--allow-shell", action="store_true")
    p_vf.add_argument("--origin-sha256", default=None)
    p_vf.add_argument("--no-cache", action="store_true")

    p_cp = sub.add_parser("checkpoint")
    p_cp.add_argument("root")
    p_cp.add_argument("--brick", required=True)

    p_rc = sub.add_parser("recover")
    p_rc.add_argument("root")
    p_rc.add_argument("--origin-sha256", default=None)
    p_rc.add_argument("--apply-rollback", action="store_true")
    p_rc.add_argument("--target-brick", default=None)

    p_ho = sub.add_parser("handoff")
    p_ho.add_argument("root")
    p_ho.add_argument("--next-brick", required=True)
    p_ho.add_argument("--deps", nargs="*", default=None)
    p_ho.add_argument("--max-chars", type=int, default=4000)

    args = p.parse_args()
    if args.cmd == "event":
        rt = LedgerRuntime(args.root)
        rec = rt.append_event(
            args.type,
            brick_id=args.brick,
            state_from=args.from_state,
            state_to=args.to_state,
            idempotency_key=args.idempotency_key,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "transition":
        rt = LedgerRuntime(args.root)
        gate_policy = {"interrupt_before": args.interrupt_before} if args.interrupt_before else None
        rec = rt.transition(
            args.brick,
            args.from_state,
            args.to_state,
            idempotency_key=args.idempotency_key,
            gate_policy=gate_policy,
            approved=args.approved,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if rec.get("gate_paused"):
            sys.exit(3)
    elif args.cmd == "rebuild":
        rt = LedgerRuntime(args.root, auto_reconcile=False)
        n = rt.rebuild_projection()
        print(f"REBUILT_EVENTS={n}")
    elif args.cmd == "verify":
        rec = verify_brick(
            args.root,
            args.brick,
            args.files,
            forbid_regex=args.forbid_regex,
            check_cmd=args.check_cmd,
            allow_shell=args.allow_shell,
            origin_sha256=args.origin_sha256,
            use_cache=not args.no_cache,
            force=args.no_cache,
        )
        print(json.dumps(rec, ensure_ascii=False))
        sys.exit(0 if rec["commit_allowed"] else 2)
    elif args.cmd == "checkpoint":
        rec = save_brick_checkpoint(args.root, args.brick)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "recover":
        rec = recover_project(
            args.root,
            expected_origin_sha256=args.origin_sha256,
            apply_rollback=args.apply_rollback,
            target_brick=args.target_brick,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "handoff":
        rec = build_handoff_package(
            args.root,
            args.next_brick,
            dep_bricks=args.deps,
            max_chars=args.max_chars,
        )
        print(json.dumps(rec, ensure_ascii=False))


if __name__ == "__main__":
    main()
