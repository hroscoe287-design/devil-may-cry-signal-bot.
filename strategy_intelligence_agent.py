"""Dante Strategy Intelligence Agent.

A deterministic, auditable strategy-family agent. It consumes completed real
broker OHLC candles, runs the causal benchmark strategy library, groups
correlated strategies into independent families, and returns CALL/PUT/WAIT
with a strength index. It is deliberately not an LLM making opaque live trades.

DI remains Dante's direction authority (+DI > -DI = CALL; -DI > +DI = PUT).
This agent may confirm or abstain, but may never reverse the DI leader.
Strength is NOT a calibrated win probability.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from strategy_benchmark import build_signals


FAMILY_MEMBERS = {
    "DI MOMENTUM": ("DANTE_DI", "DANTE_SUPREME_DI", "DANTE_SUPER_X"),
    "MARKET STRUCTURE": ("DANTE_DI_FRACTAL", "DANTE_ZIGZAG_STRUCTURE"),
    "TREND FOLLOWING": ("EMA_TREND", "SUPERTREND"),
    "BREAKOUT": ("DONCHIAN_BREAKOUT",),
    "MEAN REVERSION": ("MEAN_REVERSION",),
    "BUYER / SELLER PRESSURE": ("CANDLE_PRESSURE", "DANTE_BUYER_SELLER"),
    "FUTURE SIGHT": ("DANTE_FUTURE_SIGHT",),
}


def _side(value: Any) -> str:
    value = str(value or "WAIT").upper()
    return value if value in ("CALL", "PUT") else "WAIT"


@dataclass
class StrategyIntelligenceAgent:
    min_di_gap: float = 3.0
    min_active_families: int = 2
    min_alignment: float = 0.60

    def analyze(self, candles, indicator_values=None, asset=None, timeframe=None):
        """Analyze one immutable snapshot of completed real OHLC candles."""
        indicator_values = indicator_values or {}
        if not candles or len(candles) < 80:
            return {
                "agent": "DANTE STRATEGY INTELLIGENCE",
                "status": "WARMING UP",
                "decision": "WAIT",
                "direction": "WAIT",
                "strength": 0.0,
                "is_probability": False,
                "reason": f"Need at least 80 completed real candles; received {len(candles or [])}.",
                "active_families": 0,
                "families": {},
                "automatic_execution": False,
            }
        frame = pd.DataFrame(candles)
        try:
            signals = build_signals(frame, min_di_gap=self.min_di_gap)
        except Exception as exc:
            return {
                "agent": "DANTE STRATEGY INTELLIGENCE",
                "status": "ANALYSIS ERROR",
                "decision": "WAIT",
                "direction": "WAIT",
                "strength": 0.0,
                "is_probability": False,
                "reason": f"{type(exc).__name__}: {exc}",
                "active_families": 0,
                "families": {},
                "automatic_execution": False,
            }

        last = signals.iloc[-1]
        try:
            plus_di = float(indicator_values.get("plus_di"))
            minus_di = float(indicator_values.get("minus_di"))
            di_gap = abs(plus_di - minus_di)
            di_side = "CALL" if plus_di > minus_di else "PUT" if minus_di > plus_di else "WAIT"
        except (TypeError, ValueError):
            plus_di = minus_di = None
            di_gap = 0.0
            di_side = "WAIT"

        families = {}
        for family, members in FAMILY_MEMBERS.items():
            votes = {name: _side(last.get(name)) for name in members}
            active = [side for side in votes.values() if side in ("CALL", "PUT")]
            if not active:
                continue
            calls, puts = active.count("CALL"), active.count("PUT")
            side = "CALL" if calls > puts else "PUT" if puts > calls else "WAIT"
            agreement = max(calls, puts) / len(active)
            families[family] = {
                "direction": side,
                "agreement": round(agreement, 3),
                "members": votes,
                "active_members": len(active),
            }

        active_families = [v for v in families.values() if v["direction"] in ("CALL", "PUT")]
        aligned = sum(1 for v in active_families if v["direction"] == di_side)
        opposing = sum(1 for v in active_families if v["direction"] != di_side)
        total = len(active_families)
        alignment = aligned / total if total else 0.0
        family_quality = (
            sum(v["agreement"] for v in active_families if v["direction"] == di_side) / aligned
            if aligned else 0.0
        )
        regime = str(last.get("REGIME", "MIXED"))
        gap_quality = max(0.0, min(1.0, di_gap / 12.0))
        breadth = min(1.0, total / 5.0)
        strength = 100.0 * (
            0.55 * alignment + 0.20 * family_quality +
            0.15 * gap_quality + 0.10 * breadth
        )

        # A range-only mean-reversion vote cannot be treated as confirmation
        # of a trend. It is counted only when the benchmark regime is ranging.
        if regime != "MEAN_REVERT" and families.get("MEAN REVERSION", {}).get("direction") == di_side:
            # Keep the family visible but remove it from independent trend confirmation.
            active_families = [v for k, v in families.items()
                               if k != "MEAN REVERSION" and v["direction"] in ("CALL", "PUT")]
            aligned = sum(1 for v in active_families if v["direction"] == di_side)
            opposing = sum(1 for v in active_families if v["direction"] != di_side)
            total = len(active_families)
            alignment = aligned / total if total else 0.0
            strength = 100.0 * (0.55 * alignment + 0.20 * family_quality +
                                0.15 * gap_quality + 0.10 * min(1.0, total / 5.0))

        qualified = (
            di_side in ("CALL", "PUT")
            and di_gap >= self.min_di_gap
            and aligned >= self.min_active_families
            and alignment >= self.min_alignment
            and opposing <= max(1, aligned - 1)
        )
        decision = di_side if qualified else "WAIT"
        if di_side == "WAIT":
            reason = "WAIT: +DI and -DI do not establish a leader."
        elif di_gap < self.min_di_gap:
            reason = f"WAIT: DI gap {di_gap:.2f} is below {self.min_di_gap:.2f}."
        elif aligned < self.min_active_families:
            reason = f"WAIT: only {aligned} independent strategy families confirm {di_side}; need {self.min_active_families}."
        elif alignment < self.min_alignment or opposing > max(1, aligned - 1):
            reason = f"WAIT: strategy families conflict ({aligned}/{total} aligned, {opposing} opposing)."
        else:
            reason = f"{di_side}: DI leader confirmed by {aligned}/{total} independent strategy families in {regime} regime."

        return {
            "agent": "DANTE STRATEGY INTELLIGENCE",
            "status": "CONFIRMED" if decision in ("CALL", "PUT") else "WAIT",
            "decision": decision,
            "direction": di_side,
            "strength": round(max(0.0, min(100.0, strength)), 1),
            "strength_label": ("DEVIL TRIGGER" if strength >= 90 else "EXCELLENT" if strength >= 80
                               else "GREAT" if strength >= 75 else "GOOD" if strength >= 70
                               else "NOT STRONG"),
            "is_probability": False,
            "di_gap": round(di_gap, 3),
            "regime": regime,
            "aligned_families": aligned,
            "opposing_families": opposing,
            "active_families": total,
            "alignment": round(alignment * 100.0, 1),
            "families": families,
            "strategy_snapshot": {name: _side(last.get(name)) for name in signals.columns
                                  if name not in ("REGIME", "DI_GAP", "DI_SPREAD", "EFFICIENCY_RATIO",
                                                  "VARIANCE_RATIO", "ATR")},
            "asset": asset,
            "timeframe": timeframe,
            "reason": reason,
            "automatic_execution": False,
            "mode": "SIGNAL_ONLY",
        }
