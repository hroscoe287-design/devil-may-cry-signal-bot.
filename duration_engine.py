"""Continuation-duration estimation kept separate from DI direction authority.

This module never chooses CALL or PUT. It measures whether independent momentum,
structure and volatility readings support continuation of a direction already
chosen by the +DI / -DI leader.
"""

def _number(values, key):
    try:
        value = values.get(key)
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _side(value, threshold=0.0):
    if value is None:
        return "WAIT"
    if value > threshold:
        return "CALL"
    if value < -threshold:
        return "PUT"
    return "WAIT"


def estimate_continuation_duration(values, future_sight, di_side, timeframe_seconds):
    """Return continuation alignment and a conservative estimated candle window.

    Scores are alignment diagnostics, not calibrated probabilities. DI direction
    is passed in and is never changed by this function.
    """
    values = values or {}
    future_sight = future_sight or {}
    readings = []

    def add(name, side, weight):
        if side in ("CALL", "PUT") and weight > 0:
            readings.append({"indicator": name, "direction": side, "weight": round(float(weight), 3)})

    # Vortex measures whether directional flow remains aligned and whether a
    # projected crossover is approaching.
    vortex = _number(values, "vortex_spread")
    vortex_side = _side(vortex, 0.015)
    vortex_velocity = _number(values, "vortex_velocity")
    vortex_weight = 1.0
    if vortex_velocity is not None and vortex_side != "WAIT":
        if (vortex_velocity > 0 and vortex_side == "CALL") or (vortex_velocity < 0 and vortex_side == "PUT"):
            vortex_weight += 0.2
    add("Vortex flow", vortex_side, vortex_weight)

    # A confirmed fractal remains useful only while it is recent.
    fractal_side = values.get("fractal_last_arrow_side")
    fractal_age = _number(values, "fractal_last_arrow_age")
    if fractal_side in ("CALL", "PUT") and fractal_age is not None and 0 <= fractal_age <= 12:
        add("Confirmed fractal structure", fractal_side, max(0.15, 1.0 - fractal_age / 14.0))

    # Momentum is the change in the oscillator/power reading, not whether its
    # absolute level happens to sit in an overbought/oversold zone.
    williams = _number(values, "williams_r")
    williams_prev = _number(values, "williams_r_prev")
    if williams is not None and williams_prev is not None:
        add("Williams %R momentum slope", _side(williams - williams_prev, 0.15), 0.65)

    bulls = _number(values, "bulls_power")
    bulls_prev = _number(values, "bulls_power_prev")
    if bulls is not None and bulls_prev is not None:
        add("Bulls Power momentum slope", _side(bulls - bulls_prev, 0.0), 0.75)

    # DI gap dynamics are diagnostics for runway/exhaustion only. They are
    # deliberately excluded from independent continuation votes and score.
    di_gap = _number(values, "di_spread")
    di_gap_velocity = _number(values, "di_velocity")
    di_gap_acceleration = _number(values, "di_acceleration")
    di_sign = 1.0 if di_side == "CALL" else -1.0 if di_side == "PUT" else 0.0
    directional_gap = (di_gap * di_sign) if di_gap is not None else None
    directional_gap_velocity = (di_gap_velocity * di_sign) if di_gap_velocity is not None else None
    directional_gap_acceleration = (di_gap_acceleration * di_sign) if di_gap_acceleration is not None else None

    # Aggregate buyer/seller evidence into one independent pressure reading;
    # do not count three correlated transforms of the same candle data as
    # three separate confirmations.
    pressure_values = [
        (_number(values, "buyer_seller_wick_pressure"), 0.04),
        (_number(values, "buyer_seller_volume_pressure"), 0.04),
        (_number(values, "buyer_seller_force_index"), 0.05),
    ]
    pressure_values = [v for v, threshold in pressure_values if v is not None]
    if pressure_values:
        pressure_mean = sum(pressure_values) / len(pressure_values)
        add("Buyer/seller pressure ensemble", _side(pressure_mean, 0.04), 0.8)

    # Alligator structure is independent of DI: lips must lead the jaw and
    # continue moving in the same direction to count as follow-through.
    lips, jaw = _number(values, "lips"), _number(values, "jaw")
    lips_prev, jaw_prev = _number(values, "lips_prev"), _number(values, "jaw_prev")
    if None not in (lips, jaw, lips_prev, jaw_prev):
        alligator_side = "CALL" if lips > jaw and lips > lips_prev else (
            "PUT" if lips < jaw and lips < lips_prev else "WAIT"
        )
        add("Williams Alligator structure", alligator_side, 0.8)
    add("Market flow", values.get("flow_side"), 0.5)
    add("Candle pressure", values.get("supreme_candle_pressure_side"), 0.5)

    # Future Sight contributes its six-reading ensemble, but only when the
    # complete 30-candle analysis is ready.
    keys = ("dominance", "momentum_acceleration", "swing_structure",
            "wick_rejection", "breakout_pressure", "reversal_continuation")
    fs_values = []
    for key in keys:
        try:
            fs_values.append(max(-1.0, min(1.0, float(future_sight.get(key) or 0.0))))
        except (TypeError, ValueError):
            fs_values.append(0.0)
    active = [x for x in fs_values if abs(x) >= 0.12]
    fs_net = sum(active)
    fs_side = "CALL" if fs_net > 0 else "PUT" if fs_net < 0 else "WAIT"
    if future_sight.get("ready") and active:
        add("Future Sight six-reading ensemble", fs_side, 1.5)

    total_weight = sum(x["weight"] for x in readings)
    aligned_weight = sum(x["weight"] for x in readings if x["direction"] == di_side) if di_side in ("CALL", "PUT") else 0.0
    opposing_weight = sum(x["weight"] for x in readings if x["direction"] != di_side) if di_side in ("CALL", "PUT") else 0.0
    alignment = 100.0 * aligned_weight / total_weight if total_weight > 0 and di_side in ("CALL", "PUT") else 0.0
    active_count = len(readings)

    # Separate 100-point continuation assessment. These points estimate
    # follow-through/duration only; they never select or reverse DI direction.
    # Missing optional readings are excluded from the denominator so a short
    # startup history does not artificially crush the score.
    continuation_parts = []

    def award(name, maximum, available, strength):
        if not available or di_side not in ("CALL", "PUT"):
            return
        value = max(0.0, min(1.0, float(strength or 0.0)))
        continuation_parts.append({
            "indicator": name,
            "points": round(maximum * value, 2),
            "max_points": float(maximum),
        })

    # Confirmed fractal structure is independent confirmation, age-weighted.
    if fractal_side in ("CALL", "PUT") and fractal_age is not None and 0 <= fractal_age <= 12:
        fractal_strength = max(0.0, 1.0 - fractal_age / 14.0)
        award("Confirmed Fractal Structure", 10, True,
              fractal_strength if fractal_side == di_side else 0.0)

    # Future Sight: six completed-candle readings contribute as one ensemble.
    if future_sight.get("ready") and active:
        fs_alignment = max(0.0, min(1.0, (fs_net * (1.0 if di_side == "CALL" else -1.0)) /
                                      max(1e-9, sum(abs(x) for x in active))))
        fs_magnitude = sum(abs(x) for x in active) / len(active)
        # Alignment measures agreement, not raw signal amplitude. When every
        # active Future Sight reading points with DI, this component is fully aligned.
        # Magnitude remains available to the duration/runway logic elsewhere.
        award("Future Sight", 15, True, fs_alignment)

    if bulls is not None and bulls_prev is not None:
        bulls_delta = bulls - bulls_prev
        bulls_side = _side(bulls_delta, 0.0)
        bulls_strength = min(1.0, abs(bulls_delta) / max(1e-9, abs(bulls) * 0.25 + 1e-6))
        award("Bulls Power Momentum", 10, True,
              bulls_strength if bulls_side == di_side else 0.0)

    if williams is not None and williams_prev is not None:
        williams_delta = williams - williams_prev
        williams_side = _side(williams_delta, 0.15)
        williams_strength = 1.0 if williams_side == di_side else 0.0
        # Do not reward an exhausted extreme even if the last tiny slope agrees.
        if (di_side == "CALL" and williams >= -8.0) or (di_side == "PUT" and williams <= -92.0):
            williams_strength *= 0.25
        award("Williams %R", 10, True, williams_strength)

    flow_side = values.get("flow_side")
    flow_efficiency = _number(values, "flow_efficiency_ratio")
    if flow_side in ("CALL", "PUT"):
        award("LOGOS Price Action / Flow", 10, True,
              (1.0 if flow_side == di_side else 0.0) *
              (max(0.25, min(1.0, flow_efficiency)) if flow_efficiency is not None else 0.5))

    # Buyer/seller ensemble contributes once, only when real component data exists.
    if pressure_values:
        pressure_strength = min(1.0, abs(pressure_mean) / 0.35)
        pressure_side = _side(pressure_mean, 0.04)
        award("Buyer/Seller Pressure", 10, True,
              pressure_strength if pressure_side == di_side else 0.0)

    # Alligator continuation: aligned structure plus a rising/falling lips line.
    if None not in (lips, jaw, lips_prev, jaw_prev):
        alligator_strength = min(1.0, abs(lips - jaw) /
                                 max(1e-9, abs(lips_prev - jaw_prev) + 1e-6))
        award("Williams Alligator", 10, True,
              alligator_strength if alligator_side == di_side else 0.0)

    atr_ratio_for_score = _number(values, "atr_expansion_ratio")
    if atr_ratio_for_score is not None:
        # ATR supplies movement runway, not direction. Reward expanding range
        # moderately; avoid giving full points to a dead/contracting market.
        atr_runway = max(0.0, min(1.0, (atr_ratio_for_score - 0.75) / 0.55))
        award("ATR Volatility Runway", 10, True, atr_runway)

    if vortex is not None:
        vortex_strength = min(1.0, abs(vortex) / 0.20)
        award("Vortex Continuation", 5, True,
              vortex_strength if vortex_side == di_side else 0.0)

    candle_side = values.get("supreme_candle_pressure_side")
    candle_pressure_value = _number(values, "supreme_candle_pressure")
    if candle_side in ("CALL", "PUT"):
        candle_strength = min(1.0, abs(candle_pressure_value or 0.0))
        award("Candle Follow-Through", 10, True,
              candle_strength if candle_side == di_side else 0.0)

    # ZigZag swing structure adds continuation points only; it never changes DI direction.
    zigzag_side = values.get("zigzag_direction")
    zigzag_age = _number(values, "zigzag_last_age")
    if zigzag_side in ("CALL", "PUT") and zigzag_age is not None and zigzag_age <= 20:
        add("ZigZag swing structure", zigzag_side, max(0.2, 1.0 - zigzag_age / 25.0))
        award("ZigZag Structure", 10, True,
              (1.0 if zigzag_side == di_side else 0.0) * max(0.2, 1.0 - zigzag_age / 25.0))

    continuation_available = sum(x["max_points"] for x in continuation_parts)
    continuation_earned = sum(x["points"] for x in continuation_parts)
    continuation_score = (100.0 * continuation_earned / continuation_available
                          if continuation_available > 0 else 0.0)
    continuation_breakdown = continuation_parts

    # Expansion indicates available movement/runway, not direction.
    atr_ratio = _number(values, "atr_expansion_ratio")
    volatility_expanding = bool(values.get("volatility_expanding") or values.get("bbw_expanding"))
    if atr_ratio is not None and atr_ratio >= 1.10:
        volatility_expanding = True

    expected_bars = 0
    if di_side in ("CALL", "PUT"):
        expected_bars = 1
        if alignment >= 50 and active_count >= 2:
            expected_bars += 1
        if alignment >= 65 and active_count >= 3:
            expected_bars += 1
        if alignment >= 80 and active_count >= 4:
            expected_bars += 1
        if volatility_expanding and alignment >= 65 and active_count >= 3:
            expected_bars += 1

        # A projected Vortex crossover against DI is an early warning that the
        # current move may have less runway.
        projected_side = values.get("vortex_projected_side")
        cross_eta = _number(values, "vortex_cross_eta_candles")
        if projected_side in ("CALL", "PUT") and projected_side != di_side and cross_eta is not None and cross_eta <= 2.0:
            expected_bars -= 1

        # Extreme oscillator readings can signal exhaustion in the current leg.
        if williams is not None and ((di_side == "CALL" and williams >= -8.0) or (di_side == "PUT" and williams <= -92.0)):
            expected_bars -= 1

        # A substantial, expanding DI gap gives the current leg more runway;
        # a small or contracting gap shortens the estimate even if secondary
        # oscillators still look aligned. This is duration logic, not a veto.
        if directional_gap is not None:
            if directional_gap >= 8.0 and (directional_gap_velocity or 0.0) > 0.12:
                expected_bars += 1
            elif directional_gap < 3.0:
                expected_bars = min(expected_bars, 1)
            elif directional_gap_velocity is not None and directional_gap_velocity < -0.25:
                expected_bars -= 1
        expected_bars = max(1, min(5, expected_bars))

    return {
        "expected_duration_candles": expected_bars,
        "recommended_duration_seconds": expected_bars * int(timeframe_seconds) if expected_bars else None,
        "duration_confidence": round(continuation_score, 1),
        "duration_alignment": round(alignment, 1),
        "continuation_score": round(continuation_score, 1),
        "continuation_points_earned": round(continuation_earned, 2),
        "continuation_points_available": round(continuation_available, 2),
        "continuation_score_components": continuation_breakdown,
        "duration_aligned_weight": round(aligned_weight, 3),
        "duration_opposing_weight": round(opposing_weight, 3),
        "duration_support": readings,
        "duration_active_readings": active_count,
        "duration_volatility_expanding": volatility_expanding,
        "di_gap": round(directional_gap, 3) if directional_gap is not None else None,
        "di_gap_velocity": round(directional_gap_velocity, 3) if directional_gap_velocity is not None else None,
        "di_gap_acceleration": round(directional_gap_acceleration, 3) if directional_gap_acceleration is not None else None,
        "duration_note": "Estimated continuation window from DI gap expansion/persistence plus supporting indicators; alignment is not a probability or guarantee.",
    }
