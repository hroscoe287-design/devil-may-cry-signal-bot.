class DMCSignalEngine:
    """Weighted Dante confluence engine; scores normalized to 100%, signal-only."""

    # Raw indicator maxima total 145; confidence is normalized to 0–100%.
    WEIGHTS = {
        "DI direction": 15,
        "DI crossover": 10,
        "DI wide X strength": 20,
        "Confirmed fractal": 20,
        "Aroon": 10,
        "OsMA": 10,
        "Williams Alligator": 20,
        "EMA alignment": 10,
        "MACD": 10,
        "RSI": 10,
        "Candle quality / fakeout protection": 10,
    }
    MAX_SCORE = sum(WEIGHTS.values())
    DIRECTIONAL_GROUP = (
        "DI Engine", "Fractal", "Aroon", "OsMA", "Williams Alligator"
    )
    MIN_SCORE = 40
    MIN_DIRECTIONAL_AGREEMENT = 2
    # DI must lead with a meaningful trend and separation; one additional
    # strategy team (Aroon+OsMA together, or Alligator) must confirm it.
    MIN_DI_SPREAD = 1.5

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
            "BIG X INCOMING — DI crossover is expanding strongly; prepare for the full move." if state == "WIDE_X_EXPANDING" and wide_x else
            "SMALL X DEVELOPING — QUICK MOVE POSSIBLE. Consider a shorter trade duration to reduce reversal exposure." if small_x and velocity_side == di_side else
            "DI momentum is reversing; current direction is unstable." if risk == "HIGH" else
            "Small DI separation: use a shorter horizon and watch for reversal." if small_x else
            "DI spread is weakening; shorten the expected signal horizon." if state == "WIDE_X_FADING" else
            "DI spread and momentum are expanding; duration remains a model estimate." if state == "WIDE_X_EXPANDING" else
            "Watch the next DI updates for confirmation."
        )
        display_state = (
            "BIG_X_INCOMING" if state == "WIDE_X_EXPANDING" and wide_x else
            "SMALL_X_DEVELOPING" if small_x and velocity_side == di_side else state
        )
        return {
            "momentum_state": display_state, "fakeout_risk": risk, "fakeout_warning": warning,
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
            "x_alert": (
                "BIG_X_INCOMING" if state == "WIDE_X_EXPANDING" and wide_x else
                "SMALL_X_DEVELOPING" if small_x and velocity_side == di_side else
                "SMALL_X_CAUTION" if small_x else "NO_X_ALERT"
            ),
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
        velocity, acceleration = v.get("di_velocity"), v.get("di_acceleration")
        previous_spread = v.get("di_spread_prev")
        di_crossed = (
            di_side != "WAIT" and previous_spread is not None and
            ((previous_spread <= 0 < spread) or (previous_spread >= 0 > spread))
        )
        velocity_side = "CALL" if velocity is not None and velocity > 0 else "PUT" if velocity is not None and velocity < 0 else "WAIT"
        acceleration_side = "CALL" if acceleration is not None and acceleration > 0 else "PUT" if acceleration is not None and acceleration < 0 else "WAIT"
        di_spread_widening_now = (
            previous_spread is not None and spread is not None and
            abs(spread) > abs(previous_spread)
        )

        # DI + confirmed fractal + wide-X development form the primary strategy.
        # The ADX main line is deliberately excluded; only +DI/-DI are used.
        # Fractal agreement boosts the score but never blocks DI strength points.
        # Pocket Option arrow orientation: upward/upper fractal = bearish PUT;
        # downward/lower fractal = bullish CALL. Use OHLC pivots, not arrow colors.
        fractal_up = bool(v.get("fractal_up_arrow"))
        fractal_down = bool(v.get("fractal_down_arrow"))
        fractal_side = "PUT" if fractal_up and not fractal_down else "CALL" if fractal_down and not fractal_up else "WAIT"
        early_up = bool(v.get("fractal_early_up_arrow"))
        early_down = bool(v.get("fractal_early_down_arrow"))
        early_fractal_side = "PUT" if early_up and not early_down else "CALL" if early_down and not early_up else "WAIT"
        di_fractal_agree = di_side != "WAIT" and fractal_side == di_side
        di_early_fractal_agree = (
            di_side != "WAIT" and fractal_side == "WAIT" and early_fractal_side == di_side
        )

        # Give a clearly labelled provisional candidate a small early score
        # after one closed right-side candle. It is NOT a confirmed fractal.
        # Once the full three-candle right wing closes, award the full 17 points.
        fractal_display_side = fractal_side if fractal_side != "WAIT" else early_fractal_side
        fractal_points = 20.0 if fractal_side != "WAIT" else (12.0 if di_early_fractal_agree else 8.0) if early_fractal_side != "WAIT" else 0.0
        fractal_detail = (
            f"CONFIRMED period-3 {fractal_side}; DI agreement {di_fractal_agree}"
            if fractal_side != "WAIT" else
            f"PROVISIONAL early period-3 candidate {early_fractal_side}; one closed right candle; "
            f"DI agreement {di_early_fractal_agree}; can disappear before confirmation"
            if early_fractal_side != "WAIT" else
            "No confirmed or provisional period-3 fractal"
        )

        # DI direction and fractal confirmation are separate visible score rows.
        award("DI direction", di_side, 15.0 if di_side != "WAIT" else 0.0,
              f"+DI {plus_di}; -DI {minus_di}; leader {di_side}")
        award("DI crossover", di_side if di_crossed else "WAIT",
              10.0 if di_crossed else 7.0 if (di_side != "WAIT" and velocity_side == di_side and di_spread_widening_now) else 0.0,
              f"DI crossed on latest update: {di_crossed}; leader {di_side}")
        award("Confirmed fractal", fractal_display_side, fractal_points, fractal_detail)

        # The wide-X component scores separation and its development together.
        # A developing gap can earn points without a confirmed/matching fractal.
        di_spread_widening_now = (
            previous_spread is not None and spread is not None and
            abs(spread) > abs(previous_spread)
        )
        separation_base = 14.0 * self._clamp(abs(spread or 0.0) / 12.0) if di_side != "WAIT" else 0.0
        widening_bonus = (
            3.0 if di_spread_widening_now and velocity_side == di_side else
            1.5 if di_spread_widening_now else 0.0
        )
        momentum_bonus = (
            2.0 * self._clamp(abs(velocity or 0.0) / 1.5)
            if velocity_side == di_side else 0.0
        )
        acceleration_bonus = (
            2.0 * self._clamp(abs(acceleration or 0.0) / 0.75)
            if acceleration_side == di_side else 0.0
        )
        raw_separation_points = separation_base + widening_bonus + momentum_bonus + acceleration_bonus
        # A compact/small X can still earn meaningful points, but it must
        # score below a genuinely wide X. This keeps small-X signals eligible
        # while communicating their greater reversal exposure.
        separation_points = (
            min(10.0, raw_separation_points)
            if abs(spread or 0.0) < 8.0
            else min(20.0, raw_separation_points)
        )
        award("DI wide X strength", di_side, separation_points,
              f"DI spread {spread}; widening {di_spread_widening_now}; velocity {velocity}; acceleration {acceleration}")

        hist, previous_hist = v.get("osma_hist"), v.get("osma_hist_prev")
        osma_side = "CALL" if hist is not None and hist > 0 else "PUT" if hist is not None and hist < 0 else "WAIT"
        au, ad = v.get("aroon_up"), v.get("aroon_down")
        aroon_spread = au - ad if au is not None and ad is not None else None
        previous_spread = v.get("aroon_spread_prev")
        aroon_side = "CALL" if aroon_spread is not None and aroon_spread > 0 else "PUT" if aroon_spread is not None and aroon_spread < 0 else "WAIT"
        widening = aroon_spread is not None and previous_spread is not None and abs(aroon_spread) > abs(previous_spread)
        aroon_osma_agree = aroon_side != "WAIT" and aroon_side == osma_side
        aroon_quality = 9.0 * self._clamp(abs(aroon_spread) / 60.0) if aroon_side != "WAIT" else 0.0
        aroon_bonus = 1.0 if aroon_osma_agree else (0.5 if widening else 0.0)
        award("Aroon", aroon_side, aroon_quality + aroon_bonus,
              f"Up {au} | Down {ad} | spread {aroon_spread} | widening {widening} | Aroon/OsMA agree {aroon_osma_agree}")

        strengthening = hist is not None and previous_hist is not None and (
            (hist > 0 and hist > previous_hist) or (hist < 0 and hist < previous_hist)
        )
        osma_points = (8.0 if osma_side != "WAIT" else 0.0) + (
            1.0 if osma_side != "WAIT" and strengthening else 0.0
        ) + (1.0 if aroon_osma_agree else 0.0)
        award("OsMA", osma_side, osma_points,
              f"Histogram {hist} | previous {previous_hist} | strengthening {strengthening} | Aroon/OsMA agree {aroon_osma_agree}")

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
            (12 if alligator_full_stack else 8) +
            (5 if expanding else 0) +
            (3 if candle_agrees else 0)
        ) if alligator_side != "WAIT" else 0
        award("Williams Alligator", alligator_side, alligator_points,
              f"Jaw {jaw} | Teeth {teeth} | Lips {lips} | full stack {alligator_full_stack} | expanding {expanding} | candle agrees {candle_agrees}")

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
        award("EMA alignment", ema_side, 10 if ema_quality else 0,
              f"EMA9 {ema9} | EMA21 {ema21} | price confirms {ema_quality}")

        macd_hist, previous_macd = v.get("macd_hist"), v.get("macd_hist_prev")
        macd_side = "CALL" if macd_hist is not None and macd_hist > 0 else "PUT" if macd_hist is not None and macd_hist < 0 else "WAIT"
        macd_expanding = (
            macd_hist is not None and previous_macd is not None and
            ((macd_hist > 0 and macd_hist > previous_macd) or
             (macd_hist < 0 and macd_hist < previous_macd))
        )
        macd_points = 10 if macd_side != "WAIT" and macd_expanding else 0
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
        award("RSI", rsi_side, 10 if rsi_quality else 0,
              f"RSI(5) {rsi_value}; quality band required for points")

        # Supporting candle-quality points: useful confirmation, not a hard signal gate.
        candle_side = v.get("candle_direction", "WAIT")
        body_ratio = v.get("candle_body_ratio") or 0.0
        wick_ratio = v.get("opposing_wick_ratio")
        fakeout_ok = (
            di_side != "WAIT" and candle_side == di_side and body_ratio >= 0.35 and
            wick_ratio is not None and wick_ratio <= 0.55 and abs(spread or 0.0) >= self.MIN_DI_SPREAD
        )
        award("Candle quality / fakeout protection", di_side if fakeout_ok else "WAIT", 10 if fakeout_ok else 0,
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
        # Individual indicator maxima total 100 points. DI is the directional
        # authority. Other strategies may confirm or veto, but cannot outvote
        # DI and flip the signal direction.
        # The weighted score chooses the direction. DI is the strongest family,
        # but it is NOT a mandatory gate: other indicators can still produce a
        # lower-confidence signal when DI and fractal disagree or DI is unclear.
        preliminary_call = call
        preliminary_put = put
        side = "CALL" if preliminary_call > preliminary_put else "PUT" if preliminary_put > preliminary_call else "WAIT"
        aligned = sum(1 for direction in directional.values() if direction == side) if side != "WAIT" else 0
        aroon_osma_confirmed = side != "WAIT" and aroon_side == side and osma_side == side
        alligator_confirmed = side != "WAIT" and alligator_side == side
        secondary_confirmed = aroon_osma_confirmed or alligator_confirmed

        # Independent judgment layer: the weighted score measures confluence;
        # this layer evaluates whether the setup makes directional sense.
        # A developing wide X can qualify before the full fractal wing closes,
        # but it must have at least one independent supporting family.
        judgment_evidence = []
        judgment_score = 0
        def judge(label, points, detail):
            nonlocal judgment_score
            judgment_score += points
            judgment_evidence.append({
                "factor": label, "points": points, "detail": detail
            })

        judge("DI directional authority", 2 if side != "WAIT" else 0,
              f"DI leader is {side}")
        x_developing = (
            side != "WAIT" and di_spread_widening_now and velocity_side == side
        )
        x_established = abs(spread or 0.0) >= 8.0
        judge("Wide X development", 2 if x_developing else 1 if x_established else 0,
              f"spread={spread}; widening={di_spread_widening_now}; velocity={velocity_side}")
        judge("Fractal confirmation",
              2 if di_fractal_agree else 1 if di_early_fractal_agree else
              -2 if fractal_side not in ("WAIT", side) else 0,
              f"confirmed={fractal_side}; provisional={early_fractal_side}; DI={side}")
        judge("Aroon", 1 if aroon_side == side and side != "WAIT" else
              -1 if aroon_side not in ("WAIT", side) else 0, f"Aroon={aroon_side}")
        judge("OsMA", 1 if osma_side == side and side != "WAIT" else
              -1 if osma_side not in ("WAIT", side) else 0, f"OsMA={osma_side}")
        judge("Williams Alligator", 1 if alligator_side == side and side != "WAIT" else
              -1 if alligator_side not in ("WAIT", side) else 0, f"Alligator={alligator_side}")
        judge("Candle quality", 1 if fakeout_ok else 0,
              f"clean={fakeout_ok}; body={body_ratio:.2f}; opposing_wick={wick_ratio}")
        opposing_families = sum(
            1 for direction in (fractal_side, aroon_side, osma_side, alligator_side)
            if direction not in ("WAIT", side)
        ) if side != "WAIT" else 0
        hard_veto = (
            side == "WAIT" or
            (velocity_side not in ("WAIT", side) and acceleration_side not in ("WAIT", side)) or
            opposing_families >= 2 or
            (candle_side not in ("WAIT", side) and wick_ratio is not None and wick_ratio >= 0.70)
        )
        judgment_threshold = 4
        judgment_passed = (
            side != "WAIT" and judgment_score >= judgment_threshold and
            not hard_veto and (
                di_fractal_agree or di_early_fractal_agree or
                x_developing and any(x == side for x in (aroon_side, osma_side, alligator_side)) or
                secondary_confirmed
            )
        )
        judgment = {
            "decision": "APPROVE" if judgment_passed else "HOLD",
            "score": judgment_score,
            "threshold": judgment_threshold,
            "hard_veto": hard_veto,
            "opposing_families": opposing_families,
            "evidence": judgment_evidence,
            "summary": (
                "Directional setup passes independent judgment"
                if judgment_passed else
                "Judgment veto: conflicting evidence or reversal risk"
                if hard_veto else
                "Judgment is waiting for stronger independent evidence"
            ),
        }

        call_total = round(call, 1)
        put_total = round(put, 1)
        leader = "CALL" if call_total > put_total else "PUT" if put_total > call_total else "WAIT"
        raw_score = max(call_total, put_total)
        score = round(100.0 * raw_score / self.MAX_SCORE, 1)
        spread_ok = spread is not None and abs(spread) >= self.MIN_DI_SPREAD
        enough_agreement = aligned >= self.MIN_DIRECTIONAL_AGREEMENT
        # No mandatory DI/fractal agreement, no mandatory secondary-confirmation
        # gate, and no minimum DI spread gate. Small X setups remain eligible;
        # their lower score and reversal-risk label communicate weaker quality.
        # Weighted total is the decision rule. Do not require DI, fractal,
        # or another named family to agree as a separate hard gate.
        # Generate is an evaluation, not a signal button: require both the weighted score and the independent judgment gate. Otherwise remain WAIT, even when one side has a temporary point lead.
        approved = leader != "WAIT" and score >= self.MIN_SCORE and judgment_passed
        signal = leader if approved else "WAIT"
        score_label = (
            "DEVIL TRIGGER" if score >= 90 else
            "EXCELLENT" if score >= 80 else
            "GREAT" if score >= 75 else
            "GOOD" if score >= 70 else
            "SHAKEY" if score >= 60 else "WEAK"
        )
        duration = self._duration_guidance(
            v, votes, di_side, spread, velocity, acceleration
        )
        reasons = []
        if leader == "WAIT":
            reasons.append("Indicators are balanced; waiting for a directional edge")
        if not spread_ok:
            reasons.append("DI separation is small or unclear; reversal risk is elevated")
        if not enough_agreement:
            reasons.append("Directional agreement is limited; signal confidence is reduced")
        if not secondary_confirmed:
            reasons.append("No full secondary confirmation; signal may be weaker")
        if score < self.MIN_SCORE:
            reasons.append(f"Weighted score {score:.1f}% is below {self.MIN_SCORE}%")
        reason = (
            f"{signal} confirmed by weighted confluence: {score:.1f}% ({raw_score:.1f}/{self.MAX_SCORE} raw points)"
            if approved else "; ".join(reasons) or "Waiting for stronger confluence"
        )
        return {
            "signal": signal,
            "score": score,
            "confidence": score,
            "raw_score": raw_score,
            "max_score": self.MAX_SCORE,
            "score_label": score_label,
            "win_probability": 50,
            "probability_label": "NOT A WIN-RATE ESTIMATE — uncalibrated",
            "weighted_leader": leader,
            "di_leader": di_side,
            "di_projection": (
                "DI_WIDENING" if di_spread_widening_now and velocity_side == di_side else
                "DI_NARROWING" if di_spread_widening_now is False and side != "WAIT" else
                "DI_UNCLEAR"
            ),
            "projected_crossing_candles": None,
            "reason": reason,
            "votes": votes,
            "call_points": call_total,
            "put_points": put_total,
            "call_percent": round(100.0 * call_total / self.MAX_SCORE, 1),
            "put_percent": round(100.0 * put_total / self.MAX_SCORE, 1),
            "aligned_components": aligned,
            "required_components": self.MIN_DIRECTIONAL_AGREEMENT,
            "secondary_confirmed": secondary_confirmed,
            "judgment": judgment,
            "automatic_execution": False,
            "mode": "SIGNAL_ONLY",
            **duration,
        }
