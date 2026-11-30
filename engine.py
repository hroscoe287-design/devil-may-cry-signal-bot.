class DMCSignalEngine:
    """Weighted 100-point Dante confluence engine; signal-only, never executes trades."""

    # Four strategy teams; component votes are internal calculations, not separate strategies.
    WEIGHTS = {
        "DI direction / ADX strength": 10,
        "DI separation": 8,
        "DI velocity": 7,
        "DI acceleration": 5,
        "Fractal": 10,
        "DI + Fractal agreement": 5,
        "Aroon directional dominance": 7,
        "Aroon strength / movement": 2,
        "OsMA momentum direction": 7,
        "OsMA histogram expansion": 3,
        "Aroon + OsMA agreement": 6,
        "Williams Alligator": 15,
        "Supertrend": 5,
        "EMA alignment": 2,
        "MACD": 2,
        "RSI": 2,
        "Candle quality / fakeout protection": 4,
    }
    DIRECTIONAL_GROUP = (
        "DI Engine", "Fractal", "Aroon", "OsMA", "Williams Alligator"
    )
    MIN_SCORE = 70
    MIN_DIRECTIONAL_AGREEMENT = 2
    # DI must lead with a meaningful trend and separation; one additional
    # strategy team (Aroon+OsMA together, or Alligator) must confirm it.
    MIN_DI_SPREAD = 3.0
    MIN_ADX = 12.0

    @staticmethod
    def _clamp(value, low=0.0, high=1.0):
        return max(low, min(high, float(value)))

    @staticmethod
    def _duration_guidance(values, votes, di_side, spread, velocity, acceleration):
        """Recommend a signal horizon from DI momentum; never execute a trade."""
        tf = max(1, int(values.get("selected_timeframe_seconds") or 10))
        gap = abs(spread or 0.0)
        small_x, wide_x = gap < 8.0, gap >= 15.0
        velocity_side = "CALL" if (velocity or 0) > 0 else "PUT" if (velocity or 0) < 0 else "WAIT"
        acceleration_side = "CALL" if (acceleration or 0) > 0 else "PUT" if (acceleration or 0) < 0 else "WAIT"
        aligned = sum(1 for item in votes if item["direction"] == di_side) if di_side != "WAIT" else 0
        opposing = sum(1 for item in votes if item["direction"] not in (di_side, "WAIT")) if di_side != "WAIT" else 0
        reversing = di_side == "WAIT" or velocity_side not in ("WAIT", di_side) or (
            acceleration_side not in ("WAIT", di_side) and opposing >= 2
        )
        if reversing:
            state, risk, fraction = "MOMENTUM_REVERSING", "HIGH", None
        elif small_x:
            state = "SMALL_X_DEVELOPING" if velocity_side == di_side else "SMALL_X_UNCONFIRMED"
            risk = "LOW" if velocity_side == di_side and aligned >= 3 else "MODERATE"
            fraction = 0.45 if velocity_side == di_side and aligned >= 2 else 0.35
        elif wide_x and velocity_side == di_side and acceleration_side in ("WAIT", di_side):
            state, risk, fraction = "WIDE_X_EXPANDING", "LOW", 0.90
        elif wide_x:
            state, risk, fraction = "WIDE_X_FADING", "MODERATE", 0.55
        else:
            state, risk = "DI_CROSSOVER_BUILDING", "MODERATE"
            fraction = 0.65 if velocity_side == di_side else 0.40
        seconds = max(2, min(tf, int(round(tf * fraction)))) if fraction is not None else None
        warning = (
            "DI momentum is reversing; current direction is unstable." if risk == "HIGH" else
            "Small DI separation: use a shorter horizon and watch for reversal." if small_x else
            "DI spread is weakening; shorten the expected signal horizon." if state == "WIDE_X_FADING" else
            "DI spread and momentum are expanding; duration remains a model estimate." if state == "WIDE_X_EXPANDING" else
            "Watch the next DI updates for confirmation."
        )
        return {
            "momentum_state": state, "fakeout_risk": risk, "fakeout_warning": warning,
            "recommended_duration_seconds": seconds,
            "duration_basis": "chart timeframe multiplied by momentum-adjusted fraction; recommendation only",
            "di_spread": round(spread, 3) if spread is not None else None,
            "di_velocity": round(velocity, 3) if velocity is not None else None,
            "di_acceleration": round(acceleration, 3) if acceleration is not None else None,
            "di_leader": di_side,
            "di_momentum_direction": velocity_side,
            "di_spread_widening": (
                values.get("di_spread_prev") is not None and spread is not None and
                abs(spread) > abs(values.get("di_spread_prev"))
            ),
            "small_x": small_x, "wide_x": wide_x,
        }

    def evaluate(self, result):
        if not result.get("ready"):
            return {
                "signal": "WAIT", "score": 0, "confidence": 0,
                "win_probability": 50, "probability_label": "NOT A WIN-RATE ESTIMATE",
                "score_label": "WEAK",
                "reason": result.get("reason", "Waiting for data"), "votes": [],
                "automatic_execution": False, "mode": "SIGNAL_ONLY",
                "aligned_components": 0, "required_components": 1,
            }

        v = result["values"]
        call = put = 0.0
        votes = []

        def award(name, side, points, detail):
            nonlocal call, put
            points = round(self._clamp(points, 0, self.WEIGHTS[name]), 1)
            if side == "CALL":
                call += points
            elif side == "PUT":
                put += points
            votes.append({
                "indicator": name, "direction": side or "WAIT",
                "points": points, "max_points": self.WEIGHTS[name], "detail": detail,
            })

        plus_di, minus_di = v.get("plus_di"), v.get("minus_di")
        spread = plus_di - minus_di if plus_di is not None and minus_di is not None else None
        di_side = "CALL" if spread is not None and spread > 0 else "PUT" if spread is not None and spread < 0 else "WAIT"
        adx = v.get("adx") or 0.0
        velocity, acceleration = v.get("di_velocity"), v.get("di_acceleration")
        velocity_side = "CALL" if velocity is not None and velocity > 0 else "PUT" if velocity is not None and velocity < 0 else "WAIT"
        acceleration_side = "CALL" if acceleration is not None and acceleration > 0 else "PUT" if acceleration is not None and acceleration < 0 else "WAIT"

        # The four DI sub-scores all belong to one mandatory directional vote.
        di_points = 10 * self._clamp(adx / 20.0) if di_side != "WAIT" else 0
        award("DI direction / ADX strength", di_side, di_points, f"+DI {plus_di} | -DI {minus_di} | ADX {adx}")
        award("DI separation", di_side,
              8 * self._clamp(abs(spread or 0.0) / 12.0) if di_side != "WAIT" else 0,
              f"DI spread {spread}; soft DI floor {self.MIN_DI_SPREAD}")
        velocity_points = 7 * self._clamp(abs(velocity or 0.0) / 1.8) if velocity_side == di_side and di_side != "WAIT" else 0
        acceleration_points = 5 * self._clamp(abs(acceleration or 0.0) / 1.2) if acceleration_side == di_side and di_side != "WAIT" else 0
        award("DI velocity", velocity_side, velocity_points, f"DI spread change per candle {velocity}")
        award("DI acceleration", acceleration_side, acceleration_points, f"Change in DI velocity {acceleration}")

        # Custom user mapping: upper fractal arrow is bearish; lower is bullish.
        fractal_side = "PUT" if v.get("fractal_up_arrow") else "CALL" if v.get("fractal_down_arrow") else "WAIT"
        award("Fractal", fractal_side, 10 if fractal_side != "WAIT" else 0,
              "Period 3; confirmed fresh pivot only; up arrow=PUT, down arrow=CALL; confirmation is a bonus, never a prerequisite")
        # Partnership bonus: a confirmed fractal aligned with DI gets extra weight.
        spread_widening = (
            v.get("di_spread_prev") is not None and spread is not None and
            abs(spread) > abs(v.get("di_spread_prev"))
        )
        di_fractal_agree = di_side != "WAIT" and fractal_side == di_side
        di_fractal_bonus = (
            5 if di_fractal_agree and (
                abs(spread or 0.0) >= self.MIN_DI_SPREAD and
                (spread_widening or velocity_side == di_side or acceleration_side == di_side)
            ) else
            3 if di_fractal_agree else 0
        )
        award("DI + Fractal agreement", di_side if di_fractal_agree else "WAIT",
              di_fractal_bonus,
              f"DI/fractal agree {di_fractal_agree}; DI spread widening {spread_widening}")

        au, ad = v.get("aroon_up"), v.get("aroon_down")
        aroon_spread = au - ad if au is not None and ad is not None else None
        previous_spread = v.get("aroon_spread_prev")
        aroon_side = "CALL" if aroon_spread is not None and aroon_spread > 0 else "PUT" if aroon_spread is not None and aroon_spread < 0 else "WAIT"
        widening = aroon_spread is not None and previous_spread is not None and abs(aroon_spread) > abs(previous_spread)
        aroon_direction_points = 7 * self._clamp(abs(aroon_spread) / 50.0) if aroon_side != "WAIT" else 0
        aroon_movement_points = 2 if aroon_side != "WAIT" and widening else 0
        award("Aroon directional dominance", aroon_side, aroon_direction_points,
              f"Up {au} | Down {ad} | spread {aroon_spread}")
        award("Aroon strength / movement", aroon_side, aroon_movement_points,
              f"Aroon spread widening {widening}")

        hist, previous_hist = v.get("osma_hist"), v.get("osma_hist_prev")
        osma_side = "CALL" if hist is not None and hist > 0 else "PUT" if hist is not None and hist < 0 else "WAIT"
        strengthening = hist is not None and previous_hist is not None and (
            (hist > 0 and hist > previous_hist) or (hist < 0 and hist < previous_hist)
        )
        award("OsMA momentum direction", osma_side, 7 if osma_side != "WAIT" else 0,
              f"Histogram direction {hist}")
        award("OsMA histogram expansion", osma_side,
              3 if osma_side != "WAIT" and strengthening else 0,
              f"Histogram {hist} | previous {previous_hist} | strengthening {strengthening}")
        aroon_osma_agree = aroon_side != "WAIT" and aroon_side == osma_side
        aroon_osma_bonus = 6 if aroon_osma_agree and widening and strengthening else (
            4 if aroon_osma_agree else 0
        )
        award("Aroon + OsMA agreement", aroon_side if aroon_osma_agree else "WAIT",
              aroon_osma_bonus,
              f"Aroon/OsMA agree {aroon_osma_agree}; Aroon widening {widening}; OsMA strengthening {strengthening}")

        jaw, teeth, lips = v.get("jaw"), v.get("teeth"), v.get("lips")
        alligator_side = "WAIT"
        candle_side = v.get("candle_direction", "WAIT")
        price = v.get("price")
        alligator_full_stack = False
        if None not in (jaw, teeth, lips):
            if lips > teeth > jaw:
                alligator_side, alligator_full_stack = "CALL", True
            elif lips < teeth < jaw:
                alligator_side, alligator_full_stack = "PUT", True
            # Developing alignment: use price relative to the lips and the
            # direction of the jaw/lips structure, even before a full stack.
            elif price is not None and lips > jaw and price > lips:
                alligator_side = "CALL"
            elif price is not None and lips < jaw and price < lips:
                alligator_side = "PUT"
        mouth = abs(lips - jaw) if alligator_side != "WAIT" else 0
        previous_mouth = v.get("alligator_mouth_prev")
        expanding = previous_mouth is not None and mouth > previous_mouth
        candle_agrees = (
            alligator_side != "WAIT" and candle_side == alligator_side and price is not None and
            ((alligator_side == "CALL" and price > lips) or (alligator_side == "PUT" and price < lips))
        )
        alligator_points = (
            (9 if alligator_full_stack else 6) +
            (3 if expanding else 0) +
            (3 if candle_agrees else 0)
        ) if alligator_side != "WAIT" else 0
        award("Williams Alligator", alligator_side, alligator_points,
              f"Jaw {jaw} | Teeth {teeth} | Lips {lips} | full stack {alligator_full_stack} | expanding {expanding} | candle agrees {candle_agrees}")

        supertrend_side = "CALL" if v.get("supertrend_direction") == 1 else (
            "PUT" if v.get("supertrend_direction") == -1 else "WAIT"
        )
        supertrend_price_confirm = (
            supertrend_side == "CALL" and price is not None and
            v.get("supertrend") is not None and price >= v.get("supertrend")
        ) or (
            supertrend_side == "PUT" and price is not None and
            v.get("supertrend") is not None and price <= v.get("supertrend")
        )
        award("Supertrend", supertrend_side,
              5 if supertrend_price_confirm else 0,
              f"ATR(10) x 3.0 | direction {supertrend_side} | price confirms {supertrend_price_confirm} | line {v.get('supertrend')}")

        ema9, ema21 = v.get("ema9"), v.get("ema21")
        ema_side = "CALL" if ema9 is not None and ema21 is not None and ema9 > ema21 else (
            "PUT" if ema9 is not None and ema21 is not None and ema9 < ema21 else "WAIT"
        )
        price_for_ema = v.get("price")
        ema_quality = (
            ema_side != "WAIT" and price_for_ema is not None and
            ((ema_side == "CALL" and price_for_ema > ema9) or
             (ema_side == "PUT" and price_for_ema < ema9))
        )
        award("EMA alignment", ema_side, 2 if ema_quality else 0,
              f"EMA9 {ema9} | EMA21 {ema21} | price confirms {ema_quality}")

        macd_hist, previous_macd = v.get("macd_hist"), v.get("macd_hist_prev")
        macd_side = "CALL" if macd_hist is not None and macd_hist > 0 else "PUT" if macd_hist is not None and macd_hist < 0 else "WAIT"
        macd_expanding = (
            macd_hist is not None and previous_macd is not None and
            ((macd_hist > 0 and macd_hist > previous_macd) or
             (macd_hist < 0 and macd_hist < previous_macd))
        )
        macd_points = 2 if macd_side != "WAIT" and macd_expanding else 0
        award("MACD", macd_side, macd_points,
              f"Histogram {macd_hist} | previous {previous_macd} | expanding {macd_expanding}")

        rsi_value = v.get("rsi5")
        rsi_side = "CALL" if rsi_value is not None and 50 < rsi_value < 70 else (
            "PUT" if rsi_value is not None and 30 < rsi_value < 50 else "WAIT"
        )
        rsi_quality = (
            rsi_side == "CALL" and rsi_value is not None and 52 <= rsi_value <= 65
        ) or (
            rsi_side == "PUT" and rsi_value is not None and 35 <= rsi_value <= 48
        )
        award("RSI", rsi_side, 2 if rsi_quality else 0,
              f"RSI(5) {rsi_value}; quality band required for points")

        # Supporting candle-quality points: useful confirmation, not a hard signal gate.
        candle_side = v.get("candle_direction", "WAIT")
        body_ratio = v.get("candle_body_ratio") or 0.0
        wick_ratio = v.get("opposing_wick_ratio")
        fakeout_ok = (
            di_side != "WAIT" and candle_side == di_side and body_ratio >= 0.35 and
            wick_ratio is not None and wick_ratio <= 0.55 and abs(spread or 0.0) >= self.MIN_DI_SPREAD
        )
        award("Candle quality / fakeout protection", di_side if fakeout_ok else "WAIT", 4 if fakeout_ok else 0,
              f"body ratio {body_ratio:.2f} | opposing wick {wick_ratio} | clean candle {fakeout_ok}")

        # Count only the five primary directional families, not the extra
        # supporting indicators or the four DI sub-components separately.
        directional = {
            "DI Engine": di_side,
            "Fractal": fractal_side,
            "Aroon Up / Down": aroon_side,
            "OsMA": osma_side,
            "Williams Alligator": alligator_side,
        }
        # Four strategy teams: DI + Fractal (45), Aroon + OsMA (25),
        # Alligator (10), and supporting confirmation (20). DI direction
        # remains the directional safety check, but fractal is never required.
        # DI is the directional authority. Other strategies may confirm or
        # veto, but cannot outvote DI and flip the signal direction.
        side = di_side
        aligned = sum(1 for direction in directional.values() if direction == side) if side != "WAIT" else 0
        aroon_osma_confirmed = (
            side != "WAIT" and aroon_side == side and osma_side == side
        )
        alligator_confirmed = side != "WAIT" and alligator_side == side
        secondary_confirmed = aroon_osma_confirmed or alligator_confirmed
        alligator_strong_opposition = (
            side != "WAIT" and alligator_side not in ("WAIT", side) and
            alligator_full_stack and expanding
        )
        strong_di_reversal = (
            side != "WAIT" and velocity_side not in ("WAIT", side) and abs(velocity or 0.0) >= 0.75
        )
        candle_rejection = (
            side != "WAIT" and candle_side not in ("WAIT", side) and
            (v.get("opposing_wick_ratio") or 0.0) >= 0.65
        )
        strong_opposition = strong_di_reversal or candle_rejection
        score = call if side == "CALL" else put if side == "PUT" else 0.0
        di_is_strong = (
            side != "WAIT" and di_side == side and
            abs(spread or 0.0) >= self.MIN_DI_SPREAD and adx >= self.MIN_ADX
        )
        passes = (
            side != "WAIT" and score >= self.MIN_SCORE and
            aligned >= self.MIN_DIRECTIONAL_AGREEMENT and di_is_strong and
            secondary_confirmed and not strong_opposition and
            not alligator_strong_opposition
        )
        signal = side if passes else "WAIT"
        confidence = min(100, round(score))
        score_label = (
            "DEVIL TRIGGER" if confidence >= 90 else
            "EXCELLENT" if confidence >= 80 else
            "GREAT" if confidence >= 75 else
            "GOOD" if confidence >= 70 else
            "SHAKEY" if confidence >= 60 else
            "WEAK"
        )
        # Keep the historical-probability field explicitly uncalibrated.
        win_probability = 50
        duration = self._duration_guidance(v, votes, di_side, spread, velocity, acceleration)
        di_spread_widening = (
            v.get("di_spread_prev") is not None and spread is not None and
            abs(spread) > abs(v.get("di_spread_prev"))
        )
        crossing_toward = (
            di_side != "WAIT" and velocity_side not in ("WAIT", di_side)
        )
        projected_crossing_candles = (
            round(abs(spread) / abs(velocity), 1)
            if crossing_toward and velocity not in (None, 0) else None
        )
        di_projection = (
            "CALL_CROSSOVER_BUILDING" if crossing_toward and velocity_side == "CALL" else
            "PUT_CROSSOVER_BUILDING" if crossing_toward and velocity_side == "PUT" else
            "CALL_LEAD_EXPANDING" if di_side == "CALL" and velocity_side == "CALL" and di_spread_widening else
            "PUT_LEAD_EXPANDING" if di_side == "PUT" and velocity_side == "PUT" and di_spread_widening else
            "DI_LEAD_HOLDING" if di_side != "WAIT" else "DI_UNCLEAR"
        )

        if passes:
            reason = f"{score_label} {side}: strategy score {confidence}/100; DI direction agrees; fractal confirmation {'present' if di_fractal_agree else 'not yet present'}"
        else:
            blockers = []
            if score < self.MIN_SCORE:
                blockers.append(f"score below {self.MIN_SCORE}")
            if aligned < self.MIN_DIRECTIONAL_AGREEMENT:
                blockers.append(f"only {aligned}/5 directional confirmations")
            if not di_is_strong:
                blockers.append(f"DI strength gate not met (ADX >= {self.MIN_ADX}, DI spread >= {self.MIN_DI_SPREAD})")
            if not secondary_confirmed:
                blockers.append("need Aroon+OsMA agreement or Alligator confirmation")
            if strong_opposition:
                blockers.append("DI momentum reversal and/or strong candle rejection")
            if alligator_strong_opposition:
                blockers.append("strong opposing Alligator stack")
            reason = "WAIT: " + "; ".join(blockers or ["no clear direction"])

        return {
            "signal": signal, "score": confidence, "confidence": confidence,
            "score_label": score_label,
            "win_probability": win_probability,
            "probability_label": "UNVALIDATED; NOT A HISTORICAL WIN RATE",
            "call_score": round(call, 1), "put_score": round(put, 1),
            "score_threshold": self.MIN_SCORE, "directional_margin": round(abs(call - put), 1),
            "aligned_components": aligned, "required_components": self.MIN_DIRECTIONAL_AGREEMENT,
            "directional_votes": directional, "fractal_confirmed": fractal_side != "WAIT",
            "directional_authority": "DI_LEADS_SECONDARY_STRATEGY_CONFIRMATION", 
            "secondary_strategy_confirmed": secondary_confirmed,
            "aroon_osma_confirmed": aroon_osma_confirmed,
            "alligator_confirmed": alligator_confirmed,
            "alligator_strong_opposition": alligator_strong_opposition,
            "weighted_leader": side, "di_leader": di_side,
            "di_group_score": round(sum(x["points"] for x in votes if x["indicator"] in ("DI direction / ADX strength", "DI separation", "DI velocity", "DI acceleration", "Fractal", "DI + Fractal agreement") and x["direction"] == side), 1),
            "aroon_osma_group_score": round(sum(x["points"] for x in votes if x["indicator"] in ("Aroon directional dominance", "Aroon strength / movement", "OsMA momentum direction", "OsMA histogram expansion", "Aroon + OsMA agreement") and x["direction"] == side), 1),
            "alligator_group_score": round(sum(x["points"] for x in votes if x["indicator"] == "Williams Alligator" and x["direction"] == side), 1),
            "supertrend_group_score": round(sum(x["points"] for x in votes if x["indicator"] == "Supertrend" and x["direction"] == side), 1),
            "support_group_score": round(sum(x["points"] for x in votes if x["indicator"] in ("EMA alignment", "MACD", "RSI", "Candle quality / fakeout protection") and x["direction"] == side), 1),
            "di_momentum_direction": velocity_side,
            "di_projection": di_projection,
            "di_spread_widening": di_spread_widening,
            "projected_crossing_candles": projected_crossing_candles,
            "strong_opposition": strong_opposition, "di_gate_passed": di_is_strong,
            "reason": reason, "votes": votes, **duration,
            "automatic_execution": False, "mode": "SIGNAL_ONLY",
            "settings": {k: v[k] for k in ("fractal_period", "aroon_period", "osma_fast",
                         "osma_slow", "osma_signal_period") if k in v},
        }
