"""Dante's final, auditable multi-strategy decision agent.

The agent combines the existing custom/original indicator votes, causal OHLC
strategy families, Future Sight and historical resolved outcomes. It returns
one final CALL/PUT/WAIT and a 0-100 evidence-strength index.

Strength is not a win probability. A probability is exposed only after a
separate calibration process has enough out-of-sample observations.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from strategy_benchmark import build_signals


FAMILY_WEIGHTS = {
    "DI / DIRECTIONAL MOVEMENT": 0.22,
    "MARKET STRUCTURE": 0.14,
    "TREND FOLLOWING": 0.13,
    "MOMENTUM": 0.14,
    "BUYER / SELLER PRESSURE": 0.12,
    "BREAKOUT / VOLATILITY": 0.10,
    "FUTURE SIGHT / CONTINUATION": 0.15,
}

NAME_GROUPS = {
    "DI / DIRECTIONAL MOVEMENT": ("DI", "DIRECTION DOMINATOR", "SUPREME DI", "SUPER X"),
    "MARKET STRUCTURE": ("FRACTAL", "ZIGZAG", "ALLIGATOR", "MARKET STRUCTURE", "SWING"),
    "TREND FOLLOWING": ("EMA", "MACD", "SUPERTREND", "AROON", "TREND"),
    "MOMENTUM": ("WILLIAMS", "OSMA", "VORTEX", "MOMENTUM", "BULLS POWER", "BEARS POWER", "MPI"),
    "BUYER / SELLER PRESSURE": ("BUYER", "SELLER", "CANDLE PRESSURE", "BULLS", "BEARS", "FLOW"),
    "BREAKOUT / VOLATILITY": ("ATR", "BOLLINGER", "BREAKOUT", "BANDWIDTH", "VOLATILITY"),
    "FUTURE SIGHT / CONTINUATION": ("FUTURE SIGHT", "CONTINUATION", "PERSISTENCE", "LOGOS", "APEX"),
}


def _side(value: Any) -> str:
    value = str(value or "WAIT").upper()
    if value in ("CALL", "BUY", "UP", "BULL", "BULLISH", "LONG"):
        return "CALL"
    if value in ("PUT", "SELL", "DOWN", "BEAR", "BEARISH", "SHORT"):
        return "PUT"
    return "WAIT"


def _family(name: Any) -> str | None:
    label = str(name or "").upper()
    for family, tokens in NAME_GROUPS.items():
        if any(token in label for token in tokens):
            return family
    return None


@dataclass
class StrategyIntelligenceAgent:
    min_di_gap: float = 3.0
    min_active_families: int = 3
    min_alignment: float = 0.62
    min_family_confidence: float = 0.12
    min_history_samples: int = 30

    def analyze(
        self,
        candles,
        indicator_values=None,
        asset=None,
        timeframe=None,
        indicator_votes=None,
        extra_evidence=None,
        historical_performance=None,
    ):
        """Score one immutable completed-candle snapshot and all Dante votes."""
        indicator_values = indicator_values or {}
        indicator_votes = indicator_votes or []
        extra_evidence = extra_evidence or []
        historical_performance = historical_performance or {}
        # Forty completed bars cover the longest causal warm-up in this agent
        # (30-bar Future Sight plus confirmation context). Requiring 80 was an
        # arbitrary hard stop that discarded usable live snapshots such as 63.
        if not candles or len(candles) < 40:
            return self._wait("WARMING UP", f"Need at least 40 completed real candles; received {len(candles or [])}.", asset, timeframe)
        try:
            signals = build_signals(pd.DataFrame(candles), min_di_gap=self.min_di_gap)
        except Exception as exc:
            return self._wait("ANALYSIS ERROR", f"{type(exc).__name__}: {exc}", asset, timeframe)

        last = signals.iloc[-1]
        try:
            plus_di = float(indicator_values.get("plus_di"))
            minus_di = float(indicator_values.get("minus_di"))
            di_gap = abs(plus_di - minus_di)
            di_side = "CALL" if plus_di > minus_di else "PUT" if minus_di > plus_di else "WAIT"
        except (TypeError, ValueError):
            plus_di = minus_di = None
            di_gap, di_side = 0.0, "WAIT"

        # First add the causal candle-derived research systems.
        evidence = []
        for name in signals.columns:
            if name in ("REGIME", "DI_GAP", "DI_SPREAD", "EFFICIENCY_RATIO", "VARIANCE_RATIO", "ATR"):
                continue
            side = _side(last.get(name))
            family = _family(name)
            if side in ("CALL", "PUT") and family:
                evidence.append({"name": name, "direction": side, "family": family, "weight": 0.55, "source": "OHLC STRATEGY"})

        # Add every existing Dante custom/original vote with its earned points
        # normalized against that vote's own cap. Zero-point labels do not vote.
        seen = set()
        for row in indicator_votes:
            if not isinstance(row, dict):
                continue
            name = str(row.get("indicator") or row.get("name") or "UNKNOWN INDICATOR")
            upper_name = name.upper()
            # Volatility/runway and ADX-main diagnostics are not directional
            # votes. They may inform risk or duration elsewhere, but must not
            # manufacture CALL/PUT evidence in the final family consensus.
            if ("ATR" in upper_name or "BANDWIDTH" in upper_name
                    or upper_name.strip() == "ADX" or "ADX MAIN" in upper_name):
                continue
            side = _side(row.get("direction") or row.get("side"))
            family = _family(name)
            try:
                points = max(0.0, float(row.get("points") or 0.0))
                maximum = max(0.0, float(row.get("max_points") or 0.0))
            except (TypeError, ValueError):
                continue
            if side not in ("CALL", "PUT") or not family or maximum <= 0 or points <= 0:
                continue
            weight = min(1.0, points / maximum)
            key = (name.upper(), side)
            if key in seen:
                continue
            seen.add(key)
            evidence.append({"name": name, "direction": side, "family": family, "weight": weight, "source": "DANTE VOTE"})

        for row in extra_evidence:
            if not isinstance(row, dict):
                continue
            side = _side(row.get("direction"))
            family = row.get("family") or _family(row.get("name"))
            if side in ("CALL", "PUT") and family in FAMILY_WEIGHTS:
                try:
                    weight = max(0.0, min(1.0, float(row.get("weight", 0.5))))
                except (TypeError, ValueError):
                    weight = 0.0
                if weight > 0:
                    evidence.append({"name": str(row.get("name", "EXTRA")), "direction": side,
                                     "family": family, "weight": weight, "source": "DANTE CUSTOM"})

        # DI is a high-weight independent input, not an unchallengeable gate.
        if di_side in ("CALL", "PUT"):
            di_quality = max(0.0, min(1.0, di_gap / 12.0))
            evidence.append({"name": "LIVE +DI / -DI LEADER", "direction": di_side,
                             "family": "DI / DIRECTIONAL MOVEMENT",
                             "weight": max(0.25, di_quality), "source": "LIVE INDICATOR VALUES"})

        family_results = {}
        for family, cap in FAMILY_WEIGHTS.items():
            rows = [x for x in evidence if x["family"] == family]
            if not rows:
                continue
            # Each member contributes within its family; cap family influence
            # so correlated indicator count cannot inflate the total vote.
            call_weight = sum(x["weight"] for x in rows if x["direction"] == "CALL")
            put_weight = sum(x["weight"] for x in rows if x["direction"] == "PUT")
            total = call_weight + put_weight
            net = (call_weight - put_weight) / total if total else 0.0
            confidence = abs(net)
            side = "CALL" if net > self.min_family_confidence else "PUT" if net < -self.min_family_confidence else "WAIT"
            family_results[family] = {
                "direction": side,
                "confidence": round(confidence, 3),
                "call_weight": round(call_weight, 3),
                "put_weight": round(put_weight, 3),
                "member_count": len(rows),
                "members": [{"name": x["name"], "direction": x["direction"],
                             "weight": round(x["weight"], 3), "source": x["source"]} for x in rows],
            }

        call_score = put_score = active_weight = 0.0
        active_families = []
        for family, result in family_results.items():
            side = result["direction"]
            if side not in ("CALL", "PUT"):
                continue
            weight = FAMILY_WEIGHTS[family] * result["confidence"]
            active_weight += FAMILY_WEIGHTS[family]
            active_families.append(family)
            if side == "CALL":
                call_score += weight
            else:
                put_score += weight

        total_directional = call_score + put_score
        if total_directional <= 0:
            raw_side, alignment = "WAIT", 0.0
        else:
            alignment = max(call_score, put_score) / total_directional
            raw_side = "CALL" if call_score > put_score else "PUT" if put_score > call_score else "WAIT"

        history = historical_performance.get(raw_side.lower(), {}) if raw_side in ("CALL", "PUT") else {}
        try:
            hist_n = int(history.get("samples", 0))
            hist_rate = float(history.get("hit_rate", 0.5))
        except (TypeError, ValueError):
            hist_n, hist_rate = 0, 0.5
        # Small, capped historical adjustment. Never call this probability;
        # history is descriptive until properly calibrated out-of-sample.
        history_factor = 1.0
        if hist_n >= self.min_history_samples:
            history_factor = max(0.90, min(1.05, 1.0 + (hist_rate - 0.5) * 0.20))

        breadth = min(1.0, len(active_families) / 5.0)
        family_quality = (
            sum(family_results[f]["confidence"] for f in active_families) / len(active_families)
            if active_families else 0.0
        )
        di_alignment = 1.0 if raw_side == di_side and di_side in ("CALL", "PUT") else 0.0
        di_gap_quality = min(1.0, di_gap / 12.0)
        score = 100.0 * (
            0.55 * alignment + 0.20 * family_quality +
            0.15 * breadth + 0.10 * (0.65 * di_alignment + 0.35 * di_gap_quality)
        ) * history_factor
        score = round(max(0.0, min(100.0, score)), 1)

        qualified = (
            raw_side in ("CALL", "PUT")
            and len(active_families) >= self.min_active_families
            and alignment >= self.min_alignment
            and score >= 55.0
        )
        decision = raw_side if qualified else "WAIT"
        if raw_side == "WAIT":
            reason = "WAIT: the independent strategy families do not establish an overall direction."
        elif len(active_families) < self.min_active_families:
            reason = f"WAIT: only {len(active_families)} independent families are active; need {self.min_active_families}."
        elif alignment < self.min_alignment:
            reason = f"WAIT: CALL/PUT family evidence is conflicted ({alignment:.1%} leading-side share)."
        elif not qualified:
            reason = f"WAIT: combined evidence strength {score:.1f}/100 is below the minimum."
        else:
            reason = f"{decision}: final weighted decision from {len(active_families)} independent families; {alignment:.1%} leading-side evidence."
        label = ("DEVIL TRIGGER" if score >= 90 else "EXCELLENT" if score >= 80
                 else "GREAT" if score >= 75 else "GOOD" if score >= 70 else "NOT STRONG")
        return {
            "agent": "DANTE FINAL STRATEGY INTELLIGENCE",
            "status": "CONFIRMED" if decision in ("CALL", "PUT") else "WAIT",
            "decision": decision,
            "direction": raw_side,
            "strength": score,
            "strength_label": label,
            "is_probability": False,
            "win_probability": None,
            "calibrated": False,
            "call_evidence": round(call_score, 4),
            "put_evidence": round(put_score, 4),
            "family_alignment": round(alignment * 100.0, 1),
            "active_families": len(active_families),
            "families": family_results,
            "di_direction": di_side,
            "di_gap": round(di_gap, 3),
            "historical_context": {"samples": hist_n, "hit_rate": round(hist_rate, 4) if hist_n else None,
                                   "applied_adjustment": round(history_factor, 4)},
            "indicator_count": len(evidence),
            "indicator_evidence": evidence,
            "asset": asset,
            "timeframe": timeframe,
            "reason": reason,
            "automatic_execution": False,
            "mode": "SIGNAL_ONLY",
        }

    @staticmethod
    def _wait(status, reason, asset, timeframe):
        return {
            "agent": "DANTE FINAL STRATEGY INTELLIGENCE",
            "status": status, "decision": "WAIT", "direction": "WAIT",
            "strength": 0.0, "strength_label": "NOT STRONG",
            "is_probability": False, "win_probability": None, "calibrated": False,
            "call_evidence": 0.0, "put_evidence": 0.0, "family_alignment": 0.0,
            "active_families": 0, "families": {}, "indicator_count": 0,
            "indicator_evidence": [], "asset": asset, "timeframe": timeframe,
            "reason": reason, "automatic_execution": False, "mode": "SIGNAL_ONLY",
        }
