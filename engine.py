class DMCSignalEngine:
    """Dante's eight-indicator agreement judge. Signal-only; never executes trades."""

    INDICATORS = (
        "ADX / DI", "Fractal", "Williams Alligator", "Aroon",
        "OsMA", "EMA", "MACD", "Vortex",
    )
    MIN_AGREEMENT = 5  # 5/8 may qualify; 7/8 and 8/8 are high-confluence signals.

    @staticmethod
    def _side(value):
        if value is None:
            return "WAIT"
        return "CALL" if value > 0 else "PUT" if value < 0 else "WAIT"

    @staticmethod
    def _duration_guidance(values, votes, di_side, spread, velocity, acceleration):
        """Estimate a shorter/longer signal horizon from DI momentum; no execution."""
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
            "SMALL X DEVELOPING — QUICK MOVE POSSIBLE. Consider a shorter trade duration; reversal risk is higher." if small_x and velocity_side == di_side else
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
            "momentum_state": display_state,
            "fakeout_risk": risk,
            "fakeout_warning": warning,
            "recommended_duration_seconds": seconds,
            "duration_basis": "selected chart timeframe adjusted for DI momentum; recommendation only",
            "di_spread": round(spread, 3) if spread is not None else None,
            "di_velocity": round(velocity, 3) if velocity is not None else None,
            "di_acceleration": round(acceleration, 3) if acceleration is not None else None,
            "di_leader": di_side,
            "di_momentum_direction": velocity_side,
            "di_spread_widening": (
                values.get("di_spread_prev") is not None and spread is not None and
                abs(spread) > abs(values.get("di_spread_prev"))
            ),
            "small_x": small_x,
            "wide_x": wide_x,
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
                "score_label": "WAITING FOR DATA",
                "reason": result.get("reason", "Waiting for real candle data"),
                "votes": [], "agreement_count": 0, "agreement_total": 8,
                "automatic_execution": False, "mode": "SIGNAL_ONLY",
            }

        v = result["values"]
        plus_di, minus_di = v.get("plus_di"), v.get("minus_di")
        spread = plus_di - minus_di if plus_di is not None and minus_di is not None else None
        di_side = self._side(spread)
        adx = v.get("adx")

        # 1) Primary DI direction, with a minimal ADX activity check.
        adx_di_side = di_side if di_side != "WAIT" and adx is not None and adx >= 10 else "WAIT"
        adx_detail = f"ADX {adx}; +DI {plus_di}; -DI {minus_di}; DI leader {di_side}"

        # 2) Fractal: upper/up arrow is bearish PUT; lower/down arrow is bullish CALL.
        confirmed_up = bool(v.get("fractal_up_arrow"))
        confirmed_down = bool(v.get("fractal_down_arrow"))
        confirmed_side = "PUT" if confirmed_up and not confirmed_down else (
            "CALL" if confirmed_down and not confirmed_up else "WAIT"
        )
        early_up = bool(v.get("fractal_early_up_arrow"))
        early_down = bool(v.get("fractal_early_down_arrow"))
        early_side = "PUT" if early_up and not early_down else (
            "CALL" if early_down and not early_up else "WAIT"
        )
        fractal_side = confirmed_side if confirmed_side != "WAIT" else early_side
        fractal_detail = (
            f"CONFIRMED period-{v.get('fractal_period', 3)} fractal: {fractal_side}"
            if confirmed_side != "WAIT" else
            f"PROVISIONAL period-{v.get('fractal_period', 3)} candidate: {early_side}; may disappear"
            if early_side != "WAIT" else "No fresh confirmed or provisional period-3 fractal"
        )

        # 3) Alligator direction from the classic Lips/Teeth/Jaw stack.
        jaw, teeth, lips = v.get("jaw"), v.get("teeth"), v.get("lips")
        alligator_side = "WAIT"
        if None not in (jaw, teeth, lips):
            if lips > teeth > jaw:
                alligator_side = "CALL"
            elif lips < teeth < jaw:
                alligator_side = "PUT"
            elif v.get("price") is not None and lips > jaw and v["price"] > lips:
                alligator_side = "CALL"
            elif v.get("price") is not None and lips < jaw and v["price"] < lips:
                alligator_side = "PUT"
        alligator_detail = f"Jaw {jaw}; Teeth {teeth}; Lips {lips}; direction {alligator_side}"

        # 4-5) Aroon and OsMA are a paired confirmation team. If they disagree,
        # both abstain; if they agree, both cast that shared direction.
        au, ad = v.get("aroon_up"), v.get("aroon_down")
        aroon_spread = au - ad if au is not None and ad is not None else None
        aroon_side = self._side(aroon_spread)
        hist = v.get("osma_hist")
        osma_side = self._side(hist)
        pair_side = aroon_side if aroon_side != "WAIT" and aroon_side == osma_side else "WAIT"
        aroon_detail = f"Aroon Up {au}; Down {ad}; paired direction {pair_side}; OsMA {hist}"
        osma_detail = f"OsMA histogram {hist}; Aroon/OsMA pair direction {pair_side}"

        # 6) EMA 9/21.
        ema9, ema21 = v.get("ema9"), v.get("ema21")
        ema_side = "CALL" if ema9 is not None and ema21 is not None and ema9 > ema21 else (
            "PUT" if ema9 is not None and ema21 is not None and ema9 < ema21 else "WAIT"
        )
        ema_detail = f"EMA9 {ema9}; EMA21 {ema21}"

        # 7) MACD histogram.
        macd_hist = v.get("macd_hist")
        macd_side = self._side(macd_hist)
        macd_detail = f"MACD histogram {macd_hist}"

        # 8) Vortex (period 9): VI+ above VI- is bullish; VI- above VI+ is bearish.

        # Vortex is an additional supporting confirmation, not a ninth core
        # agreement vote: preserve the original 8-indicator judgment scale.
        vi_plus, vi_minus = v.get("vortex_plus"), v.get("vortex_minus")
        vi_spread = vi_plus - vi_minus if vi_plus is not None and vi_minus is not None else None
        vi_prev_plus, vi_prev_minus = v.get("vortex_plus_prev"), v.get("vortex_minus_prev")
        vi_prev_spread = vi_prev_plus - vi_prev_minus if vi_prev_plus is not None and vi_prev_minus is not None else None
        vortex_side = self._side(vi_spread)
        vortex_cross = (
            "BULLISH_CROSS" if vi_spread is not None and vi_prev_spread is not None and vi_spread > 0 and vi_prev_spread <= 0 else
            "BEARISH_CROSS" if vi_spread is not None and vi_prev_spread is not None and vi_spread < 0 and vi_prev_spread >= 0 else
            "BULLISH" if vortex_side == "CALL" else
            "BEARISH" if vortex_side == "PUT" else "NEUTRAL"
        )
        vortex_detail = (
            f"VI+ {vi_plus}; VI- {vi_minus}; spread {vi_spread}; "
            f"period {v.get('vortex_period', 9)}; state {vortex_cross}"
        )

        directions = [
            ("ADX / DI", adx_di_side, adx_detail),
            ("Fractal", fractal_side, fractal_detail),
            ("Williams Alligator", alligator_side, alligator_detail),
            ("Aroon", pair_side, aroon_detail),
            ("OsMA", pair_side, osma_detail),
            ("EMA", ema_side, ema_detail),
            ("MACD", macd_side, macd_detail),
            ("Vortex", vortex_side, vortex_detail),
        ]
        votes = []
        for name, direction, detail in directions:
            agrees = direction == di_side and di_side != "WAIT"
            votes.append({
                "indicator": name,
                "direction": direction,
                "points": 12.5 if agrees else 0.0,
                "max_points": 12.5,
                "detail": detail,
                "agrees_with_primary": agrees,
            })

        vortex_agrees = vortex_side == di_side and di_side != "WAIT"
        if votes:
            votes[-1]["cross_state"] = vortex_cross
        call_count = sum(1 for _, direction, _ in directions if direction == "CALL")
        put_count = sum(1 for _, direction, _ in directions if direction == "PUT")
        agreement = sum(1 for _, direction, _ in directions if direction == di_side) if di_side != "WAIT" else 0
        score = round(agreement / 8 * 100, 1)
        leader = "CALL" if call_count > put_count else "PUT" if put_count > call_count else "WAIT"
        # Candle quality is a separate confirmation layer; it does not add a ninth vote
        # or inflate the 8-indicator agreement score.
        candle_side = v.get("candle_direction", "WAIT")
        body_ratio = float(v.get("candle_body_ratio") or 0.0)
        opposing_wick = float(v.get("opposing_wick_ratio") or 0.0)
        candle_aligned = candle_side == di_side and di_side != "WAIT"
        velocity, acceleration = v.get("di_velocity"), v.get("di_acceleration")
        quality_points = 100
        quality_points -= 35 if body_ratio < 0.20 else 20 if body_ratio < 0.35 else 8 if body_ratio < 0.50 else 0
        quality_points -= 30 if opposing_wick >= 0.70 else 18 if opposing_wick >= 0.50 else 8 if opposing_wick >= 0.35 else 0
        quality_points -= 25 if candle_side not in ("WAIT", di_side) else 0
        quality_points = max(0, min(100, quality_points))
        candle_quality = (
            "HIGH" if quality_points >= 80 and candle_aligned else
            "GOOD" if quality_points >= 60 and candle_aligned else
            "FAIR" if quality_points >= 45 else "POOR"
        )
        hard_fakeout = (
            body_ratio < 0.12 or opposing_wick >= 0.82 or
            (candle_side not in ("WAIT", di_side) and body_ratio < 0.40) or
            (velocity is not None and spread is not None and velocity * spread < 0 and abs(velocity) >= 1.0)
        )
        fakeout_warning = (
            "FAKEOUT PROTECTION: blocked — weak/doji candle, rejection wick, or momentum reversal." if hard_fakeout else
            "Candle and momentum support the move." if candle_quality in ("HIGH", "GOOD") else
            "Caution: candle body/wick quality is mixed; wait for cleaner confirmation."
        )
        approved = di_side != "WAIT" and agreement >= self.MIN_AGREEMENT and not hard_fakeout
        signal = di_side if approved else "WAIT"

        score_label = (
            "UNANIMOUS — 8/8" if agreement == 8 else
            "EXTREME CONFLUENCE — 7/8" if agreement == 7 else
            "STRONG CONFLUENCE — 6/8" if agreement == 6 else
            "CONFIRMED — 5/8" if agreement == 5 else
            "MIXED — 4/8" if agreement == 4 else
            "WEAK CONFLUENCE" if agreement else "NO DIRECTION"
        )
        reason = (
            f"{signal}: {agreement}/8 indicators agree ({score:.1f}% agreement score); candle quality {candle_quality}."
            if approved else
            f"WAIT: fakeout protection blocked this setup — {fakeout_warning}"
            if hard_fakeout else
            f"WAIT: only {agreement}/8 indicators agree with the primary DI direction; need at least {self.MIN_AGREEMENT}/8."
            if di_side != "WAIT" else
            "WAIT: +DI and -DI do not have a clear directional leader."
        )

        velocity, acceleration = v.get("di_velocity"), v.get("di_acceleration")
        duration = self._duration_guidance(v, votes, di_side, spread, velocity, acceleration)
        if hard_fakeout:
            duration["fakeout_risk"] = "HIGH"
            duration["fakeout_warning"] = fakeout_warning
            duration["recommended_duration_seconds"] = None
        return {
            "signal": signal,
            "score": score,
            "confidence": score,
            "raw_score": agreement,
            "max_score": 8,
            "score_label": score_label,
            "candle_quality": candle_quality,
            "candle_quality_score": quality_points,
            "candle_body_ratio": round(body_ratio, 3),
            "opposing_wick_ratio": round(opposing_wick, 3),
            "candle_aligned": candle_aligned,
            "fakeout_protection": "BLOCKED" if hard_fakeout else "CLEAR",
            "win_probability": 50,
            "probability_label": "NOT A WIN-RATE ESTIMATE — uncalibrated",
            "weighted_leader": leader,
            "di_leader": di_side,
            "reason": reason,
            "votes": votes,
            "call_points": call_count,
            "put_points": put_count,
            "call_percent": round(call_count / 8 * 100, 1),
            "put_percent": round(put_count / 8 * 100, 1),
            "agreement_count": agreement,
            "agreement_total": 8,
            "agreement_label": f"{agreement}/8 indicators agree",
            "aroon_osma_agree": pair_side != "WAIT",
            "vortex_direction": vortex_side,
            "vortex_cross": vortex_cross,
            "vortex_agrees_with_primary": vortex_agrees,
            "vortex_support_points": 10.0 if vortex_agrees else 0.0,
            "vortex_max_points": 10.0,
            "aligned_components": agreement,
            "required_components": self.MIN_AGREEMENT,
            "secondary_confirmed": pair_side == di_side or alligator_side == di_side,
            "automatic_execution": False,
            "mode": "SIGNAL_ONLY",
            **duration,
        }
