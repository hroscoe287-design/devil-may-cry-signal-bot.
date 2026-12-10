class DMCSignalEngine:
    """Independent, exactly 200-point weighted confluence engine; displayed strength normalized to 100; signal-only."""

    WEIGHTS = {
        "SUPREME DI VOTE": 110,
        "DI Spread Strength": 50,
        "Fractal": 40,
        "Vortex": 50,
        "SUPREME INDICATOR": 0,
        "Williams %R": 15,
        "Bulls Power": 15,
        "Williams Alligator": 0,
        "Bollinger Bands": 0,
        "Aroon Up / Down": 0,
        "OsMA": 0,
        "SUPREME FLOW DETECTOR": 0,
        "EMA": 0,
        "MACD": 0,
    }
    TOTAL_POINTS = 280

    @staticmethod
    def _clamp(value, low=0.0, high=1.0):
        return max(low, min(high, float(value)))

    def evaluate(self, result):
        if not result.get("ready"):
            return {"signal": "WAIT", "score": 0, "confidence": 0,
                    "win_probability": 50, "reason": result.get("reason", "Waiting for data"),
                    "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY",
                    "score_max": self.TOTAL_POINTS, "raw_score": 0, "score_label": "SHAKY"}

        v = result["values"]
        call = put = 0.0
        votes = []

        def award(name, side, points, detail):
            nonlocal call, put
            maximum = self.WEIGHTS[name]
            if maximum <= 0:
                return
            points = round(self._clamp(points, 0, maximum), 2)
            if side == "CALL":
                call += points
            elif side == "PUT":
                put += points
            votes.append({"indicator": name, "direction": side or "WAIT",
                          "points": points, "max_points": maximum, "detail": detail})

        # Active 280-point strategy: Supreme DI (110), Vortex (50), Fractal (40), Williams %R (15), Bulls Power (15).
        plus_di, minus_di = v.get("plus_di"), v.get("minus_di")
        spread = plus_di - minus_di if plus_di is not None and minus_di is not None else None
        di_side = ("CALL" if spread is not None and spread > 0 else
                   "PUT" if spread is not None and spread < 0 else "WAIT")
        spread_prev = v.get("di_spread_prev")
        spread_prev2 = v.get("di_spread_prev2")
        di_history = [spread, spread_prev, spread_prev2]
        matching_di_bars = sum(
            1 for x in di_history
            if x is not None and ((di_side == "CALL" and x > 0) or
                                  (di_side == "PUT" and x < 0))
        ) if di_side != "WAIT" else 0

        # DI-only direction/strength: never consult the main ADX line.
        # Direction identifies the leader; dominance uses the leader's own DI
        # magnitude; persistence checks recent spread signs. Reversal warnings
        # discount this component when spread momentum turns against the leader.
        leader_di = (plus_di if di_side == "CALL" else
                     minus_di if di_side == "PUT" else 0.0) or 0.0
        di_scale = self.WEIGHTS["SUPREME DI VOTE"] / 30.0
        direction_points = 8.0 * di_scale if di_side != "WAIT" else 0.0
        dominance_points = 8.0 * self._clamp(leader_di / 30.0) * di_scale if di_side != "WAIT" else 0.0
        persistence_points = 4.0 * matching_di_bars / 3.0 * di_scale if di_side != "WAIT" else 0.0

        velocity = v.get("di_velocity")
        acceleration = v.get("di_acceleration")
        opposing_velocity = (
            di_side == "CALL" and velocity is not None and velocity < 0
        ) or (
            di_side == "PUT" and velocity is not None and velocity > 0
        )
        opposing_acceleration = (
            opposing_velocity and acceleration is not None and
            ((di_side == "CALL" and acceleration < 0) or
             (di_side == "PUT" and acceleration > 0))
        )
        # A developing reversal must materially reduce the current
        # leader's score; otherwise DI dominance can drown out Supreme.
        reversal_penalty = ((8.0 if opposing_velocity else 0.0) +
                            (4.0 if opposing_acceleration else 0.0)) * di_scale
        di_direction_points = max(
            0.0, direction_points + dominance_points + persistence_points - reversal_penalty
        )
        velocity, acceleration = v.get("di_velocity"), v.get("di_acceleration")
        # Positive DI-spread velocity predicts CALL; negative predicts PUT,
        # including before the DI lines have crossed.
        velocity_side = (
            "CALL" if velocity is not None and velocity > 0 else
            "PUT" if velocity is not None and velocity < 0 else "WAIT"
        )
        acceleration_side = (
            "CALL" if acceleration is not None and acceleration > 0 else
            "PUT" if acceleration is not None and acceleration < 0 else "WAIT"
        )
        if acceleration_side != velocity_side:
            acceleration_side = "WAIT"
        di_velocity_points = (
            7 * self._clamp(abs(velocity or 0.0) / 2.5) * di_scale
            if velocity_side != "WAIT" else 0.0
        )
        di_acceleration_points = (
            3 * self._clamp(abs(acceleration or 0.0) / 1.5) * di_scale
            if acceleration_side != "WAIT" else 0.0
        )

        # Detect a qualified pre-cross reversal before assigning the single
        # composite DI ballot. If Supreme, DI velocity, projected cross, and
        # candle pressure agree, the ballot follows the emerging side rather
        # than allowing the still-leading DI line to win by a narrow margin.
        supreme_side = v.get("supreme_side", "WAIT")
        supreme_strength = self._clamp(v.get("supreme_strength", 0.0))
        candle_pressure_side = v.get("supreme_candle_pressure_side", "WAIT")
        cross_approaching = bool(v.get("supreme_cross_approaching", False))
        early_prediction = (
            supreme_side in ("CALL", "PUT") and
            supreme_side != di_side and
            velocity_side == supreme_side and
            supreme_strength >= float(v.get("supreme_early_threshold", 0.15)) and
            cross_approaching and
            candle_pressure_side == supreme_side
        )

        # One composite DI ballot: the strongest combined directional evidence
        # wins a single 45-point vote. No DI sub-indicator casts a separate vote.
        # The DI line on top is the only directional authority. Opposing momentum
        # reduces its score as a reversal warning; it cannot flip the DI vote.
        di_vote_side = di_side
        di_vote_points = 0.0
        if di_side != "WAIT":
            di_vote_points = di_direction_points
            if velocity_side == di_side:
                di_vote_points += di_velocity_points
            if acceleration_side == di_side:
                di_vote_points += di_acceleration_points
        award("SUPREME DI VOTE", di_vote_side, di_vote_points,
              f"ONE COMBINED DI VOTE • {di_vote_points:.1f}/110 | "
              f"direction/strength {di_direction_points:.1f}/{20*di_scale:.1f} ({di_side}) | "
              f"velocity {di_velocity_points:.1f}/{7*di_scale:.1f} ({velocity_side}; change {velocity}) | "
              f"acceleration {di_acceleration_points:.1f}/{3*di_scale:.1f} ({acceleration_side}; change {acceleration}) | "
              f"DI persistence {persistence_points:.1f}/{4*di_scale:.1f} ({matching_di_bars}/3 spreads) | "
              f"reversal penalty {reversal_penalty:.1f}/{12*di_scale:.1f} | +DI {plus_di} | -DI {minus_di}")

                # Use the most recent confirmed fractal arrow as a persistent
        # directional state. It remains the active Fractal vote until a newer
        # confirmed opposite arrow appears; a newly confirmed arrow flags a
        # possible reversal. DI alignment is context only, never a veto.
        last_arrow_side = v.get("fractal_last_arrow_side")
        last_arrow_age = v.get("fractal_last_arrow_age")
        if last_arrow_side not in ("CALL", "PUT"):
            # Backward-compatible fallback for feeds that have not yet
            # populated the retained-arrow fields.
            confirmed_fractal_side = "PUT" if v.get("fractal_up_arrow") else (
                                     "CALL" if v.get("fractal_down_arrow") else "WAIT")
            early_fractal_side = "PUT" if v.get("fractal_early_up_arrow") else (
                                 "CALL" if v.get("fractal_early_down_arrow") else "WAIT")
            fractal_side = confirmed_fractal_side if confirmed_fractal_side != "WAIT" else (
                           early_fractal_side if early_fractal_side != "WAIT" else "WAIT")
            fractal_points = 40 if confirmed_fractal_side != "WAIT" else (
                             20 if early_fractal_side != "WAIT" else 0)
            fractal_detail = (
                f"NEW CONFIRMED ARROW • {fractal_side}; down arrow=BUY/CALL, "
                "up arrow=SELL/PUT"
                if confirmed_fractal_side != "WAIT" else
                f"PROVISIONAL ARROW • {fractal_side}; may repaint"
                if early_fractal_side != "WAIT" else
                "Waiting for the first confirmed fractal arrow"
            )
        else:
            fractal_side = last_arrow_side
            fractal_points = 40
            new_arrow = last_arrow_age is not None and int(last_arrow_age) == int(v.get("fractal_period", 3))
            fractal_agrees = fractal_side == di_side
            fractal_detail = (
                f"{'NEW CONFIRMED ARROW — POSSIBLE REVERSAL' if new_arrow else 'LAST CONFIRMED ARROW — PERSISTENT'} "
                f"• {fractal_side} • arrow age {last_arrow_age} candles • "
                f"{'DI ALIGNED' if fractal_agrees else 'DI NOT ALIGNED'} • "
                "down arrow=BUY/CALL, up arrow=SELL/PUT • 40/40"
            )
        # Always initialize this flag: downstream setup-stage and response fields use it
        # even when no retained confirmed arrow exists and the fallback path is active.
        fractal_agrees = fractal_side in ("CALL", "PUT") and fractal_side == di_side
        award("Fractal", fractal_side, fractal_points, fractal_detail)

        # Fractal is an independent 40-point vote; DI disagreement never erases its points.
        jaw, teeth, lips = v.get("jaw"), v.get("teeth"), v.get("lips")
        alligator_side = "WAIT"
        if None not in (jaw, teeth, lips):
            if lips > teeth > jaw:
                alligator_side = "CALL"
            elif lips < teeth < jaw:
                alligator_side = "PUT"
        mouth = abs(lips - jaw) if alligator_side != "WAIT" else 0
        previous_mouth = v.get("alligator_mouth_prev")
        expanding = previous_mouth is not None and mouth > previous_mouth
        alligator_points = (16 * (5 + (3 if expanding else 0)) / 8) if alligator_side != "WAIT" else 0
        alligator_side = alligator_side if alligator_side == di_side else "WAIT"
        award("Williams Alligator", alligator_side, alligator_points if alligator_side != "WAIT" else 0,
              f"Jaw {jaw} | Teeth {teeth} | Lips {lips} | expanding {expanding}")

        # Bollinger receives one confirmation point for trend position and volatility;
        # no separate bonus can push the 100-point system over budget.
        bb_upper, bb_middle, bb_lower = (v.get("bollinger_upper"), v.get("bollinger_middle"),
                                         v.get("bollinger_lower"))
        price = v.get("bollinger_close", v.get("price"))
        middle_slope = v.get("bollinger_middle_slope")
        bb_position = v.get("bollinger_position", "WARMING_UP")
        bb_side = "WAIT"
        if price is not None and bb_middle is not None and middle_slope is not None:
            if bb_position == "ABOVE_UPPER" and middle_slope > 0:
                bb_side = "CALL"
            elif bb_position == "BELOW_LOWER" and middle_slope < 0:
                bb_side = "PUT"
            elif price > bb_middle and middle_slope > 0:
                bb_side = "CALL"
            elif price < bb_middle and middle_slope < 0:
                bb_side = "PUT"
        bb_expanding = bool(v.get("bollinger_expanding"))
        bb_squeeze = bool(v.get("bollinger_squeeze"))
        bb_false_side = v.get("bollinger_false_breakout_side")
        bb_points = 0.0
        if bb_false_side in ("CALL", "PUT"):
            # A rejected band breakout is a warning, not a fresh directional vote.
            bb_side = "WAIT"
        elif bb_side != "WAIT":
            bb_points = 15.0 * (4.0 + (3.0 if bb_expanding else 0.0)) / 7.0
        bb_side = bb_side if bb_side == di_side else "WAIT"
        award("Bollinger Bands", bb_side, bb_points if bb_side != "WAIT" else 0,
              f"10/1.9 SMA Close | upper {bb_upper} | middle {bb_middle} | lower {bb_lower} | "
              f"position {bb_position} | expanding {bb_expanding} | squeeze {bb_squeeze} | "
              f"failed breakout {bb_false_side or 'none'}")

        # Separate DI Spread Strength vote: 40 points for gap size and 10 for widening.
        gap_now = abs(spread) if spread is not None else None
        gap_prev = abs(spread_prev) if spread_prev is not None else None
        gap_growth = (gap_now - gap_prev) if gap_now is not None and gap_prev is not None else None
        spread_side = di_side
        spread_magnitude_points = 40.0 * self._clamp((gap_now or 0.0) / 25.0)
        spread_expansion_points = 10.0 * self._clamp(max(0.0, gap_growth or 0.0) / 5.0)
        spread_strength_points = (spread_magnitude_points + spread_expansion_points
                                  if spread_side != "WAIT" else 0.0)
        spread_state = ("WIDENING" if gap_growth is not None and gap_growth > 0 else
                        "SHRINKING" if gap_growth is not None and gap_growth < 0 else
                        "STABLE / WAITING")
        award("DI Spread Strength", spread_side, spread_strength_points,
              f"DI gap {gap_now:.2f} | previous gap {gap_prev if gap_prev is not None else '—'} | "
              f"gap change {gap_growth if gap_growth is not None else '—'} ({spread_state}) | "
              f"gap size {spread_magnitude_points:.1f}/40 | expansion {spread_expansion_points:.1f}/10 | "
              f"leader {spread_side}; +DI {plus_di} | -DI {minus_di}")

        vi_plus, vi_minus = v.get("vortex_plus"), v.get("vortex_minus")
        vortex_spread = vi_plus - vi_minus if vi_plus is not None and vi_minus is not None else None
        vortex_early_side = v.get("vortex_projected_side", "WAIT")
        vortex_cross_approaching = bool(v.get("vortex_cross_approaching", False))
        vortex_side_state = "CROSSOVER APPROACHING" if vortex_cross_approaching else "TREND CONFIRMED"
        vortex_side = ("CALL" if vortex_spread is not None and vortex_spread > 0 else
                       "PUT" if vortex_spread is not None and vortex_spread < 0 else "WAIT")
        vortex_side = vortex_side if vortex_side == di_side else "WAIT"
        vortex_points = 50 * self._clamp(abs(vortex_spread) / 0.50) if vortex_side != "WAIT" else 0
        award("Vortex", vortex_side, vortex_points,
              f"VI+ {vi_plus} | VI- {vi_minus} | spread {vortex_spread} | period {v.get('vortex_period', 7)} | "
              f"velocity {v.get('vortex_velocity')} | acceleration {v.get('vortex_acceleration')} | "
              f"projected spread {v.get('vortex_projected_spread')} ({vortex_early_side}) | "
              f"{vortex_side_state} | estimated cross {v.get('vortex_cross_eta_candles')} candles")

        au, ad = v.get("aroon_up"), v.get("aroon_down")
        aroon_spread = au - ad if au is not None and ad is not None else None
        previous_spread = v.get("aroon_spread_prev")
        aroon_side = ("CALL" if aroon_spread is not None and aroon_spread > 0 else
                      "PUT" if aroon_spread is not None and aroon_spread < 0 else "WAIT")
        widening = (aroon_spread is not None and previous_spread is not None and
                    abs(aroon_spread) > abs(previous_spread))
        aroon_side = aroon_side if aroon_side == di_side else "WAIT"
        aroon_raw_points = (15 * self._clamp(abs(aroon_spread) / 100.0) *
                            (1.0 if widening else 0.8)) if aroon_side != "WAIT" else 0

        hist, previous_hist = v.get("osma_hist"), v.get("osma_hist_prev")
        osma_side = ("CALL" if hist is not None and hist > 0 else
                     "PUT" if hist is not None and hist < 0 else "WAIT")
        strengthening = (hist is not None and previous_hist is not None and
                         ((hist > 0 and hist > previous_hist) or
                          (hist < 0 and hist < previous_hist)))
        osma_side = osma_side if osma_side == di_side else "WAIT"
        osma_raw_points = (15 if strengthening else 9) if osma_side != "WAIT" else 0
        aroon_osma_agree = aroon_side != "WAIT" and aroon_side == osma_side
        aroon_points = aroon_raw_points if aroon_osma_agree else 0
        osma_points = osma_raw_points if aroon_osma_agree else 0
        award("Aroon Up / Down", aroon_side, aroon_points,
              f"Up {au} | Down {ad} | spread {aroon_spread} | widening {widening} | "
              f"Aroon/OsMA pair {'ALIGNED' if aroon_osma_agree else 'MIXED / NO POINTS'}")
        award("OsMA", osma_side, osma_points,
              f"Histogram {hist} | previous {previous_hist}; paired confirmation only | "
              f"{'ALIGNED' if aroon_osma_agree else 'MIXED / NO POINTS'}")

        ema9, ema21 = v.get("ema9"), v.get("ema21")
        ema_side = ("CALL" if ema9 is not None and ema21 is not None and ema9 > ema21 else
                    "PUT" if ema9 is not None and ema21 is not None and ema9 < ema21 else "WAIT")
        ema_side = ema_side if ema_side == di_side else "WAIT"
        award("EMA", ema_side, 0,
              f"EMA 9 {ema9} | EMA 21 {ema21}")

        macd_hist = v.get("macd_hist")
        macd_side = ("CALL" if macd_hist is not None and macd_hist > 0 else
                     "PUT" if macd_hist is not None and macd_hist < 0 else "WAIT")
        macd_side = macd_side if macd_side == di_side else "WAIT"
        award("MACD", macd_side, 0,
              f"MACD histogram {macd_hist}")

        # SUPREME combines DI-spread momentum, acceleration, DI-spread MACD,
        # Aroon pressure, price ROC, and persistence into one predictor vote.
        reversal_warning = bool(
            di_side in ("CALL", "PUT") and
            supreme_side in ("CALL", "PUT") and
            supreme_side != di_side and
            velocity_side == supreme_side
        )

        # Williams %R (9): use momentum slope, with extreme-zone exits receiving full confirmation.
        # It is supporting evidence only and cannot overrule the DI/Supreme direction.
        williams = v.get("williams_r")
        williams_prev = v.get("williams_r_prev")
        williams_side = ("CALL" if williams is not None and williams_prev is not None and williams > williams_prev else
                         "PUT" if williams is not None and williams_prev is not None and williams < williams_prev else "WAIT")
        williams_exit = ((williams is not None and williams_prev is not None and williams_prev <= -80 and williams > -80) or
                         (williams is not None and williams_prev is not None and williams_prev >= -20 and williams < -20))
        williams_side = williams_side if williams_side == di_side else "WAIT"
        williams_points = 15.0 if williams_side != "WAIT" and (williams_exit or abs(williams - williams_prev) >= 3.0) else (7.5 if williams_side != "WAIT" else 0.0)
        award("Williams %R", williams_side, williams_points,
              f"Williams %R({v.get('williams_period', 9)}) {williams} | previous {williams_prev} | "
              f"{'extreme-zone exit' if williams_exit else 'momentum slope'}; supporting vote only")

        # Bulls Power (EMA 11): positive/negative pressure plus change in pressure.
        bulls = v.get("bulls_power")
        bulls_prev = v.get("bulls_power_prev")
        bulls_side = ("CALL" if bulls is not None and bulls > 0 else
                      "PUT" if bulls is not None and bulls < 0 else "WAIT")
        bulls_side = bulls_side if bulls_side == di_side else "WAIT"
        bulls_change = (bulls - bulls_prev) if bulls is not None and bulls_prev is not None else None
        bulls_strengthening = ((bulls_side == "CALL" and bulls_change is not None and bulls_change > 0) or
                               (bulls_side == "PUT" and bulls_change is not None and bulls_change < 0))
        bulls_points = (15.0 if bulls_side != "WAIT" and bulls_strengthening else
                        7.5 if bulls_side != "WAIT" else 0.0)
        award("Bulls Power", bulls_side, bulls_points,
              f"Bulls Power EMA({v.get('bulls_power_ema_period', 11)}) {bulls} | previous {bulls_prev} | "
              f"pressure change {bulls_change} | strengthening {bulls_strengthening}; supporting vote only")

        # SUPREME FLOW DETECTOR: quality confirmation, not a direction generator.
        # It never vetoes an otherwise valid DI/Supreme signal.
        flow_candidate_side = supreme_side if early_prediction else di_side
        flow_side = v.get("flow_side", "WAIT")
        er = v.get("flow_efficiency_ratio")
        chop = v.get("flow_choppiness")
        atr_ratio = float(v.get("atr_expansion_ratio", 1.0) or 1.0)
        # Score market-quality measurements independently. ER, CHOP and ATR
        # describe trend efficiency / choppiness / volatility; none supplies a
        # direction by itself. A missing directional price-flow read must not
        # zero every quality component. Direction agreement adjusts the result.
        flow_candidate_valid = flow_candidate_side in ("CALL", "PUT")
        flow_direction_state = (
            "ALIGNED" if flow_candidate_valid and flow_side == flow_candidate_side else
            "UNCONFIRMED" if flow_candidate_valid and flow_side == "WAIT" else
            "OPPOSING" if flow_candidate_valid and flow_side in ("CALL", "PUT") else
            "NO CANDIDATE"
        )
        er_points = 0.35 * self._clamp(float(er) / 0.60) if er is not None else 0.0
        chop_points = (0.25 * self._clamp((61.8 - float(chop)) / 23.6)
                       if chop is not None else 0.0)
        expansion_points = 0.25 * self._clamp((atr_ratio - 1.0) / 0.35)
        exhaustion = bool(v.get("flow_momentum_exhaustion", False))
        stability_points = 0.15 if not exhaustion else 0.0
        flow_quality_raw = er_points + chop_points + expansion_points + stability_points
        flow_alignment_factor = (
            1.0 if flow_direction_state == "ALIGNED" else
            0.65 if flow_direction_state == "UNCONFIRMED" else
            0.25 if flow_direction_state == "OPPOSING" else 0.0
        )
        flow_points = 20 * flow_quality_raw * flow_alignment_factor
        award("SUPREME FLOW DETECTOR",
              flow_candidate_side if flow_candidate_valid else "WAIT",
              flow_points,
              f"ER({v.get('flow_er_period', 10)}) {er} = {er_points:.2f}/0.35 | "
              f"CHOP({v.get('flow_chop_period', 14)}) {chop} = {chop_points:.2f}/0.25 "
              f"(lower is trendier) | ATR expansion x{atr_ratio:.2f} = {expansion_points:.2f}/0.25 | "
              f"momentum exhaustion {'WARNING' if exhaustion else 'not detected'} "
              f"({stability_points:.2f}/0.15 stability point) | price flow {flow_side} | "
              f"candidate {flow_candidate_side} | direction {flow_direction_state} "
              f"(x{flow_alignment_factor:.2f}) | quality {flow_quality_raw:.2f}/1.00 | "
              f"awarded {flow_points:.2f}/20")

        # ATR expansion can strengthen a valid Supreme reversal forecast, but
        # never exceed its fixed 15-point budget.
        volatility_support = self._clamp(float(v.get("volatility_score", 0.0) or 0.0))
        supreme_points = (15 * self._clamp(supreme_strength + 0.5 * volatility_support)
                          if early_prediction or supreme_side == di_side else 0)
        award("SUPREME INDICATOR", supreme_side, supreme_points,
              f"{v.get('supreme_stage', 'NO CLEAR LEAD')} | strength {supreme_strength:.2f} | "
              f"projected DI gap {v.get('supreme_projected_di_spread')} | "
              f"cross ETA {v.get('supreme_cross_eta_candles')} candles | "
              f"candle pattern {v.get('supreme_candle_pattern')} "
              f"(pressure {v.get('supreme_candle_pressure')}; side {candle_pressure_side}) | "
              f"separation continuation {v.get('supreme_separation_continuation_score')} | "
              f"DI gap change {v.get('supreme_separation_change')} | "
              f"separation pressure {v.get('supreme_separation_pressure')} | "
              f"gap closing {v.get('supreme_gap_closing')} | gap widening {v.get('supreme_gap_widening')} | "
              f"live DI-spread MACD {v.get('supreme_spread_macd')} | ROC {v.get('supreme_roc')} | "
              f"ATR({v.get('atr_period', 7)}) {v.get('volatility_state', 'UNKNOWN')} "
              f"(x{float(v.get('atr_expansion_ratio', 1.0)):.2f}; score {float(v.get('volatility_score', 0.0)):.2f}) | "
              f"early threshold {v.get('supreme_early_threshold', 0.15)} | "
              f"velocity {'ALIGNED' if velocity_side == supreme_side else 'NOT ALIGNED'} | "
              f"opposes current DI leader {reversal_warning}")

        # Preserve the 280-point budget; display normalized strength on a 0–100 scale. Use the actual DI leader normally;
        # allow an early predicted side only when Supreme and DI velocity agree.
        side = di_side if di_side == supreme_side else (
            supreme_side if early_prediction else di_side
        )
        raw_score = call if side == "CALL" else put if side == "PUT" else 0.0
        raw_score = round(self._clamp(raw_score, 0, self.TOTAL_POINTS), 1)
        score = round(raw_score * 100.0 / self.TOTAL_POINTS, 1)

        # Candle quality/fakeout protection is a safety filter, not bonus points.
        body_ratio = float(v.get("candle_body_ratio") or 0.0)
        wick_ratio = float(v.get("opposing_wick_ratio") or 0.0)
        candle_direction = v.get("candle_direction", "WAIT")
        blocked = body_ratio < 0.12 or wick_ratio >= 0.82
        candle_quality = ("POOR" if blocked else
                          "HIGH" if body_ratio >= 0.55 and wick_ratio <= 0.25 else
                          "GOOD" if body_ratio >= 0.30 and wick_ratio <= 0.45 else "FAIR")
        fakeout_risk = "HIGH" if blocked else "MEDIUM" if (
            candle_direction not in ("WAIT", side) or wick_ratio > 0.55) else "LOW"
        volatility_early = bool(v.get("volatility_expanding", False))
        # Early crossover prediction is informational only; it cannot override which DI line is on top.
        signal_threshold = 55
        signal = side if side != "WAIT" and score >= signal_threshold and not blocked else "WAIT"
        spread_now = spread
        spread_before = v.get("di_spread_prev")
        widening_di = ((di_side == "CALL" and velocity is not None and velocity > 0) or
                       (di_side == "PUT" and velocity is not None and velocity < 0))
        wide_x = spread_now is not None and abs(spread_now) >= 15
        if early_prediction and side != di_side:
            setup_stage = "CROSSOVER APPROACHING — REVERSAL WATCH"
        elif di_side == "WAIT":
            setup_stage = "WAITING FOR DI CROSS"
        elif wide_x and widening_di and fractal_agrees:
            setup_stage = "WIDE X CONFIRMED"
        elif wide_x and widening_di:
            setup_stage = "WIDE X DEVELOPING"
        elif widening_di:
            setup_stage = "X DEVELOPING"
        elif spread_now is not None and abs(spread_now) <= 3:
            setup_stage = "X FORMING"
        else:
            setup_stage = "X WEAKENING / WAIT"
        if signal == "WAIT" and blocked:
            reason = "WAIT: candle-quality/fakeout protection blocked this setup; score remains informational"
        elif signal == "WAIT":
            reason = f"WAIT: leading side has {score}/100 strength ({raw_score}/280 raw points); minimum threshold is {signal_threshold}"
        else:
            reason = f"{sum(1 for vote in votes if vote['direction'] == side)}/3 active indicators favor {side}"

        aligned = sum(1 for vote in votes if vote["direction"] == side) if side != "WAIT" else 0
        confidence = round(score)
        win_probability = max(50, min(85, round(50 + max(0, score - 55) * 0.6))) if signal != "WAIT" else 50
        return {
            "signal": signal, "setup_stage": setup_stage,
            "di_direction": di_side, "di_spread": spread_now,
            "di_spread_strength": round(spread_strength_points, 2),
            "di_spread_state": spread_state,
            "di_widening": widening_di, "wide_x": bool(wide_x),
            "fractal_confirms_di": fractal_agrees,
            "score": score, "confidence": confidence,
            "score_label": ("DEVIL TRIGGER" if score >= 90 else "EXCELLENT" if score >= 80 else
                            "GREAT" if score >= 75 else "GOOD" if score >= 70 else "SHAKY"),
            "raw_score": raw_score, "score_max": self.TOTAL_POINTS,
            "win_probability": win_probability,
            "probability_label": "UNCALIBRATED MODEL ESTIMATE",
            "call_score": round(call * 100.0 / self.TOTAL_POINTS, 1), "put_score": round(put * 100.0 / self.TOTAL_POINTS, 1),
            "raw_call_score": round(call, 1), "raw_put_score": round(put, 1),
            "score_threshold": signal_threshold, "early_prediction": bool(early_prediction and side == supreme_side and side != di_side),
            "directional_margin": round(abs(call - put), 1),
            "agreement_count": aligned, "agreement_total": 3,
            "supreme_direction": v.get("supreme_side", "WAIT"),
            "reversal_warning": reversal_warning,
            "supreme_strength": v.get("supreme_strength", 0.0),
            "volatility_state": v.get("volatility_state", "UNKNOWN"),
            "volatility_expanding": bool(v.get("volatility_expanding", False)),
            "atr_expansion_ratio": v.get("atr_expansion_ratio", 1.0),
            "volatility_score": v.get("volatility_score", 0.0),
            "supreme_stage": v.get("supreme_stage", "NO CLEAR LEAD"),
            "aligned_components": aligned,
            "reason": reason,
            "votes": votes, "automatic_execution": False, "mode": "SIGNAL_ONLY",
            "bollinger_dynamic_adjustment": 0,
            "bollinger_adjustment_side": "WAIT",
            "bollinger_squeeze": bb_squeeze,
            "bollinger_expanding": bb_expanding,
            "bollinger_false_breakout_side": bb_false_side,
            "candle_quality": candle_quality,
            "candle_quality_score": round(body_ratio * (1 - wick_ratio) * 100),
            "candle_body_ratio": body_ratio,
            "opposing_wick_ratio": wick_ratio,
            "fakeout_protection": "BLOCKED" if blocked else "CLEAR",
            "fakeout_risk": fakeout_risk,
            "fakeout_warning": "Weak body or extreme rejection wick" if blocked else
                               "Check DI direction and candle close before entry",
            "settings": {k: v[k] for k in ("fractal_period", "aroon_period", "osma_fast",
                         "osma_slow", "osma_signal_period", "vortex_period",
                         "bollinger_period", "bollinger_deviation") if k in v},
        }
