class DMCSignalEngine:
    """Weighted Dante confluence engine; scores normalized to 100%, signal-only."""

    # User-approved Dante scorecard: 170 raw points, normalized to 100%.
    WEIGHTS = {
        "ADX strength": 20,
        "DI crossover / separation": 15,
        "Confirmed fractal": 20,
        "Aroon": 10,
        "OsMA": 10,
        "Williams Alligator": 20,
        "Candle quality": 20,
        "Fakeout protection": 10,
        "EMA alignment": 15,
        "MACD": 15,
        "RSI": 15,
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

        # ADX is scored as trend strength; its main line remains hidden in the UI.
        adx_value = v.get("adx")
        adx_points = 20.0 * self._clamp((adx_value or 0.0) / 35.0) if di_side != "WAIT" else 0.0
        award("ADX strength", di_side, adx_points,
              f"ADX strength {adx_value}; +DI {plus_di}; -DI {minus_di}; directional leader {di_side}")

        # DI crossover/separation is capped at 15. Small X remains eligible,
        # but earns less than a genuinely wide, expanding X.
        di_gap = abs(spread or 0.0)
        separation_base = 9.0 * self._clamp(di_gap / 12.0) if di_side != "WAIT" else 0.0
        cross_bonus = 3.0 if di_crossed else 0.0
        widening_bonus = 1.5 if di_spread_widening_now and velocity_side == di_side else 0.0
        momentum_bonus = 1.5 * self._clamp(abs(velocity or 0.0) / 1.5) if velocity_side == di_side else 0.0
        di_points = separation_base + cross_bonus + widening_bonus + momentum_bonus
        if di_gap < 8.0:
            di_points = min(7.5, di_points)
        award("DI crossover / separation", di_side, di_points,
              f"DI spread {spread}; crossed {di_crossed}; widening {di_spread_widening_now}; velocity {velocity}; acceleration {acceleration}")

        # Fractal is directional confirmation, not an independent vote:
        # opposing arrows never add points to the side opposite DI.
        fractal_agrees = fractal_display_side == di_side and di_side != "WAIT"
        aligned_fractal_points = fractal_points if fractal_agrees else 0.0
        award("Confirmed fractal", di_side if fractal_agrees else "WAIT",
              aligned_fractal_points,
              f"{fractal_detail}; primary DI agreement {fractal_agrees}")

        hist, previous_hist = v.get("osma_hist"), v.get("osma_hist_prev")
        osma_side = "CALL" if hist is not None and hist > 0 else "PUT" if hist is not None and hist < 0 else "WAIT"
        au, ad = v.get("aroon_up"), v.get("aroon_down")
        aroon_spread = au - ad if au is not None and ad is not None else None
        previous_spread = v.get("aroon_spread_prev")
        aroon_side = "CALL" if aroon_spread is not None and aroon_spread > 0 else "PUT" if aroon_spread is not None and aroon_spread < 0 else "WAIT"
        widening = aroon_spread is not None and previous_spread is not None and abs(aroon_spread) > abs(previous_spread)
        # Aroon and OsMA are one paired confirmation team. Both must agree
        # with each other AND with the DI direction before either receives points.
        aroon_osma_agree = aroon_side != "WAIT" and aroon_side == osma_side
        aroon_osma_aligned = aroon_osma_agree and aroon_side == di_side and di_side != "WAIT"
        aroon_quality = 9.0 * self._clamp(abs(aroon_spread) / 60.0) if aroon_osma_aligned else 0.0
        aroon_bonus = 1.0 if aroon_osma_aligned and widening else 0.0
        award("Aroon", di_side if aroon_osma_aligned else "WAIT",
              aroon_quality + aroon_bonus,
              f"Up {au} | Down {ad} | spread {aroon_spread} | widening {widening} | pair agrees {aroon_osma_agree} | agrees with primary DI {aroon_osma_aligned}")

        strengthening = hist is not None and previous_hist is not None and (
            (hist > 0 and hist > previous_hist) or (hist < 0 and hist < previous_hist)
        )
        osma_points = (8.0 if aroon_osma_aligned else 0.0) + (
            1.0 if aroon_osma_aligned and strengthening else 0.0
        ) + (1.0 if aroon_osma_aligned else 0.0)
        award("OsMA", di_side if aroon_osma_aligned else "WAIT", osma_points,
              f"Histogram {hist} | previous {previous_hist} | strengthening {strengthening} | pair agrees {aroon_osma_agree} | agrees with primary DI {aroon_osma_aligned}")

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
        alligator_aligned = alligator_side == di_side and di_side != "WAIT"
        award("Williams Alligator", di_side if alligator_aligned else "WAIT",
              alligator_points if alligator_aligned else 0.0,
              f"Jaw {jaw} | Teeth {teeth} | Lips {lips} | full stack {alligator_full_stack} | expanding {expanding} | candle agrees {candle_agrees} | agrees with primary DI {alligator_aligned}")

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
        ema_aligned = ema_side == di_side and di_side != "WAIT"
        ema_points = 15 if ema_aligned and ema_quality else 7.5 if ema_aligned else 0
        award("EMA alignment", di_side if ema_aligned else "WAIT", ema_points,
              f"EMA9 {ema9} | EMA21 {ema21} | price confirms {ema_quality} | agrees with primary DI {ema_aligned}")

        macd_hist, previous_macd = v.get("macd_hist"), v.get("macd_hist_prev")
        macd_side = "CALL" if macd_hist is not None and macd_hist > 0 else "PUT" if macd_hist is not None and macd_hist < 0 else "WAIT"
        macd_expanding = (
            macd_hist is not None and previous_macd is not None and
            ((macd_hist > 0 and macd_hist > previous_macd) or
             (macd_hist < 0 and macd_hist < previous_macd))
        )
        macd_aligned = macd_side == di_side and di_side != "WAIT"
        macd_points = 15 if macd_aligned and macd_expanding else 7.5 if macd_aligned else 0
        award("MACD", di_side if macd_aligned else "WAIT", macd_points,
              f"Histogram {macd_hist} | previous {previous_macd} | expanding {macd_expanding} | agrees with primary DI {macd_aligned}")

        rsi_value = v.get("rsi5")
        rsi_side = "CALL" if rsi_value is not None and 50 < rsi_value < 70 else (
            "PUT" if rsi_value is not None and 30 < rsi_value < 50 else "WAIT"
        )
        rsi_quality = (
            rsi_side == "CALL" and rsi_value is not None and 52 <= rsi_value <= 65
        ) or (
            rsi_side == "PUT" and rsi_value is not None and 35 <= rsi_value <= 48
        )
        rsi_aligned = rsi_side == di_side and di_side != "WAIT"
        rsi_points = 15 if rsi_aligned and rsi_quality else 7.5 if rsi_aligned else 0
        award("RSI", di_side if rsi_aligned else "WAIT", rsi_points,
              f"RSI(5) {rsi_value}; quality band required for points; agrees with primary DI {rsi_aligned}")

        # Candle quality has its own 20-point budget; fakeout protection is
        # separate (10 points). Both support, never reverse, the primary side.
        candle_side = v.get("candle_direction", "WAIT")
        body_ratio = v.get("candle_body_ratio") or 0.0
        wick_ratio = v.get("opposing_wick_ratio")
        candle_aligned = di_side != "WAIT" and candle_side == di_side
        candle_points = (
            (5.0 if candle_aligned else 0.0) +
            (5.0 if body_ratio >= 0.35 else 0.0) +
            (5.0 if wick_ratio is not None and wick_ratio <= 0.45 else 0.0) +
            (5.0 if candle_aligned and body_ratio >= 0.50 and wick_ratio is not None and wick_ratio <= 0.30 else 0.0)
        )
        award("Candle quality", di_side if candle_points > 0 and candle_aligned else "WAIT",
              candle_points if candle_aligned else 0.0,
              f"body ratio {body_ratio:.2f} | opposing wick {wick_ratio} | direction agrees {candle_aligned}")

        fakeout_ok = (
            di_side != "WAIT" and candle_aligned and body_ratio >= 0.35 and
            wick_ratio is not None and wick_ratio <= 0.55 and abs(spread or 0.0) >= self.MIN_DI_SPREAD
        )
        award("Fakeout protection", di_side if fakeout_ok else "WAIT",
              10.0 if fakeout_ok else 0.0,
              f"body ratio {body_ratio:.2f} | opposing wick {wick_ratio} | DI spread {spread} | protected {fakeout_ok}")

        # Count only the five primary directional families, not the extra
        # supporting indicators or the four DI sub-components separately.
        directional = {
            "DI Engine": di_side,
            "Fractal": fractal_side if di_fractal_agree else "WAIT",
            "Aroon + OsMA team": aroon_side if aroon_osma_aligned else "WAIT",
            "Williams Alligator": alligator_side if alligator_aligned else "WAIT",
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
        aroon_osma_confirmed = side != "WAIT" and aroon_osma_aligned and aroon_side == side
        alligator_confirmed = side != "WAIT" and alligator_aligned and alligator_side == side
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
        judge("Aroon + OsMA team", 2 if aroon_osma_aligned and aroon_side == side else
              -1 if aroon_side != "WAIT" and osma_side != "WAIT" and aroon_side != osma_side else 0,
              f"Aroon={aroon_side}; OsMA={osma_side}; pair aligned to DI={aroon_osma_aligned}")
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
