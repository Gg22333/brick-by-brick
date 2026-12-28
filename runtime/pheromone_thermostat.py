#!/usr/bin/env python3
"""Six-Channel Pheromone Field, Bounded PID Thermostat & Auditable Synthetic Stimuli (v3.5.0).

Pure Python 3 stdlib implementation of the Homeostasis Controller:
- Six-channel PheromoneField persisted in `.b2b/pheromone_field.json` (`schema_version: "3.5"`):
  `quality`, `deficit`, `penalty`, `consensus`, `curiosity`, `temperature`
  with MAX-MIN bounds and evaporation rate `rho`.
- Incentive-compatible Deficit Bounty ranking: combines `GOAL_WEIGHTS` with `deficit = 1 - q_i`
  so swarm workers prioritize uncovered high-weight goal dimensions instead of gaming easy bricks.
- Bounded PID closed-loop controller `u(t) = Kp*e + Ki*sum(e) + Kd*de` with Anti-windup
  integral clamping, minimum dwell-time Hysteresis, and automatic annealing (`0.0–0.2`) on
  high-risk bricks or `merge_wave`.
- Lyapunov stagnation detection (`delta_v < 0.05`) -> auditable `SYNTHETIC_STIMULUS_APPLIED`
  events capped by `max_stimuli_per_task` (never alters `B2B_ORIGIN.md` or evidence).
- Appendix B Kill-Switch: `no_adaptive=True` disables all adaptive regulation and locks
  deterministic low temperature (`0.1`).
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

_RUNTIME_DIR = os.path.dirname(os.path.abspath(__file__))
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from ledger_runtime import LedgerRuntime  # noqa: E402


CHANNELS = ("quality", "deficit", "penalty", "consensus", "curiosity", "temperature")


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


class PheromoneThermostat:
    """Unified Homeostasis Controller: 6-channel pheromone field + bounded PID + stimuli."""

    SCHEMA_VERSION = "3.5"

    def __init__(
        self,
        project_root: str,
        *,
        rho: float = 0.15,
        min_bound: float = 0.05,
        max_bound: float = 1.0,
        kp: float = 0.45,
        ki: float = 0.10,
        kd: float = 0.15,
        integral_limit: float = 1.5,
        min_dwell_steps: int = 2,
        max_stimuli_per_task: int = 3,
        no_adaptive: bool = False,
    ) -> None:
        self.project_root = os.path.abspath(project_root)
        self.field_path = os.path.join(self.project_root, ".b2b", "pheromone_field.json")
        self.rho = _clamp(rho, 0.0, 0.9)
        self.min_bound = float(min_bound)
        self.max_bound = float(max_bound)
        self.kp = float(kp)
        self.ki = float(ki)
        self.kd = float(kd)
        self.integral_limit = abs(float(integral_limit))
        self.min_dwell_steps = max(1, int(min_dwell_steps))
        self.max_stimuli_per_task = max(0, int(max_stimuli_per_task))
        self.no_adaptive = bool(no_adaptive)

        self._state = self._load_or_init()

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": self.SCHEMA_VERSION,
            "channels": {
                "quality": 0.5,
                "deficit": 0.5,
                "penalty": 0.05,
                "consensus": 0.5,
                "curiosity": 0.2,
                "temperature": 0.1 if self.no_adaptive else 0.25,
            },
            "pid": {
                "integral": 0.0,
                "last_error": 0.0,
                "dwell_steps": 0,
                "last_regime": "deterministic_low",
            },
            "lyapunov": {
                "last_v": None,
                "stagnant_streak": 0,
                "stimuli_injected": 0,
            },
            "dimensions": {},
        }

    def _load_or_init(self) -> dict[str, Any]:
        if os.path.isfile(self.field_path):
            try:
                with open(self.field_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict) and isinstance(data.get("channels"), dict):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return self._default_state()

    def save(self) -> str:
        os.makedirs(os.path.dirname(self.field_path), exist_ok=True)
        tmp = f"{self.field_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self._state, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, self.field_path)
        return self.field_path

    @property
    def channels(self) -> dict[str, float]:
        return dict(self._state["channels"])

    def evaporate(self) -> dict[str, float]:
        """Apply MAX-MIN bounded evaporation `(1 - rho) * c` across pheromone channels."""
        ch = self._state["channels"]
        for name in CHANNELS:
            if name == "temperature":
                continue
            decayed = ch.get(name, self.min_bound) * (1.0 - self.rho)
            ch[name] = round(_clamp(decayed, self.min_bound, self.max_bound), 4)
        self.save()
        return dict(ch)

    def deposit(self, channel: str, delta: float) -> float:
        if channel not in CHANNELS:
            raise ValueError(f"Unknown pheromone channel: {channel}")
        ch = self._state["channels"]
        lo = 0.0 if channel == "temperature" else self.min_bound
        updated = _clamp(ch.get(channel, lo) + float(delta), lo, self.max_bound)
        ch[channel] = round(updated, 4)
        self.save()
        return ch[channel]

    def compute_deficit_bounties(
        self,
        goal_weights: dict[str, float],
        coverage_scores: dict[str, float],
    ) -> list[dict[str, Any]]:
        """Incentive-compatible Deficit Bounty ranking combining GOAL_WEIGHTS and (1 - q_i)."""
        ranked: list[dict[str, Any]] = []
        total_w = sum(max(0.0, float(v)) for v in goal_weights.values()) or 1.0
        for dim, raw_w in goal_weights.items():
            w = max(0.0, float(raw_w)) / total_w
            q = _clamp(float(coverage_scores.get(dim, 0.0)), 0.0, 1.0)
            deficit = round(1.0 - q, 4)
            bounty = round(w * deficit * (1.0 + self._state["channels"].get("curiosity", 0.2)), 4)
            self._state["dimensions"][dim] = {"weight": round(w, 4), "quality": round(q, 4), "deficit": deficit}
            ranked.append({
                "dimension": dim,
                "weight": round(w, 4),
                "quality": round(q, 4),
                "deficit": deficit,
                "bounty_score": bounty,
            })
        ranked.sort(key=lambda item: (-item["bounty_score"], item["dimension"]))
        if ranked:
            avg_q = sum(item["quality"] for item in ranked) / len(ranked)
            self._state["channels"]["quality"] = round(_clamp(avg_q, self.min_bound, self.max_bound), 4)
            self._state["channels"]["deficit"] = round(_clamp(1.0 - avg_q, self.min_bound, self.max_bound), 4)
        self.save()
        return ranked

    def step_control(
        self,
        *,
        verification_error: float,
        lyapunov_v: float,
        is_high_risk: bool = False,
        in_merge_wave: bool = False,
        target_dimension: str = "",
        ledger_runtime: LedgerRuntime | None = None,
    ) -> dict[str, Any]:
        """Single unified Homeostasis Controller step (PID + Hysteresis + Annealing + Stimuli)."""
        if self.no_adaptive:
            self._state["channels"]["temperature"] = 0.1
            self.save()
            return {
                "schema_version": self.SCHEMA_VERSION,
                "mode": "no_adaptive_locked",
                "temperature": 0.1,
                "regime": "deterministic_low",
                "hysteresis_held": False,
                "annealed": True,
                "stimulus_applied": None,
                "stimuli_remaining": 0,
            }

        # 1. Evaporation + signal deposit
        self.evaporate()
        err = _clamp(float(verification_error), 0.0, 1.0)
        if err > 0.0:
            self.deposit("penalty", err * 0.25)
        else:
            self.deposit("consensus", 0.15)

        # 2. Bounded PID with Anti-windup
        pid = self._state["pid"]
        integral = _clamp(pid["integral"] + err, -self.integral_limit, self.integral_limit)
        derivative = err - pid["last_error"]
        u = self.kp * err + self.ki * integral + self.kd * derivative
        pid["integral"] = round(integral, 4)
        pid["last_error"] = round(err, 4)

        # Map PID output to candidate temperature (higher error -> cooler/stricter; low error -> nominal)
        raw_temp = _clamp(0.35 - 0.25 * u, 0.05, 0.85)
        candidate_regime = "strict_low" if raw_temp <= 0.20 else ("explore_high" if raw_temp >= 0.55 else "balanced")

        # 3. Minimum dwell-time Hysteresis (except safety annealing which always takes immediate effect)
        annealed = False
        hysteresis_held = False
        if is_high_risk or in_merge_wave:
            temp = round(_clamp(min(raw_temp, 0.15), 0.0, 0.20), 4)
            regime = "annealed_strict"
            pid["last_regime"] = regime
            pid["dwell_steps"] = 1
            annealed = True
        else:
            if candidate_regime != pid["last_regime"] and pid["dwell_steps"] < self.min_dwell_steps:
                hysteresis_held = True
                regime = pid["last_regime"]
                temp = self._state["channels"]["temperature"]
                pid["dwell_steps"] += 1
            else:
                regime = candidate_regime
                temp = round(raw_temp, 4)
                if candidate_regime != pid["last_regime"]:
                    pid["last_regime"] = candidate_regime
                    pid["dwell_steps"] = 1
                else:
                    pid["dwell_steps"] += 1

        # 4. Lyapunov stagnation detection & auditable Synthetic Stimulus (respecting budget cap)
        lyap = self._state["lyapunov"]
        last_v = lyap["last_v"]
        delta_v = abs(float(lyapunov_v) - float(last_v)) if last_v is not None else 1.0
        lyap["last_v"] = round(float(lyapunov_v), 4)
        if delta_v < 0.05:
            lyap["stagnant_streak"] += 1
        else:
            lyap["stagnant_streak"] = 0

        stimulus_applied: dict[str, Any] | None = None
        if (
            not annealed
            and lyap["stagnant_streak"] >= 2
            and lyap["stimuli_injected"] < self.max_stimuli_per_task
        ):
            lyap["stimuli_injected"] += 1
            temp = round(_clamp(temp + 0.30, 0.25, 0.85), 4)
            self.deposit("curiosity", 0.30)
            stimulus_applied = {
                "type": "temperature_spike_and_deficit_bounty",
                "stagnant_streak": lyap["stagnant_streak"],
                "delta_v": round(delta_v, 4),
                "target_dimension": target_dimension or "highest_deficit",
                "new_temperature": temp,
                "stimulus_index": lyap["stimuli_injected"],
                "max_stimuli_per_task": self.max_stimuli_per_task,
            }
            if ledger_runtime is not None:
                ledger_runtime.append_event(
                    "SYNTHETIC_STIMULUS_APPLIED",
                    payload=stimulus_applied,
                )

        self._state["channels"]["temperature"] = temp
        self.save()
        return {
            "schema_version": self.SCHEMA_VERSION,
            "mode": "homeostasis_pid",
            "temperature": temp,
            "pid_u": round(u, 4),
            "regime": regime,
            "hysteresis_held": hysteresis_held,
            "annealed": annealed,
            "stagnant_streak": lyap["stagnant_streak"],
            "stimulus_applied": stimulus_applied,
            "stimuli_remaining": max(0, self.max_stimuli_per_task - lyap["stimuli_injected"]),
            "channels": dict(self._state["channels"]),
        }
