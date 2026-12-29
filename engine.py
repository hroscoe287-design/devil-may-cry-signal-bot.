class DMCSignalEngine:
    """Existing weighted Dante judgment plus additive Direction Dominator, Future Sight, MPI, and learned DI/fractal continuation; signal-only."""

    WEIGHTS = {
        "SUPREME DI VOTE": 110,
        "DI Spread Strength": 85,
        "Fractal": 40,
        "Vortex": 50,
        "SUPREME INDICATOR": 0,
        "Williams %R": 40,
        "Bulls Power": 40,
        "ATR": 20,
        "Bollinger Bandwidth": 15,
        "Williams Alligator": 0,
        "Bollinger Bands": 0,
        "Aroon Up / Down": 0,
        "OsMA": 0,
        "SUPREME FLOW DETECTOR": 0,
        "EMA": 0,
        "MACD": 0,
        "LOGOS • MARKET STRUCTURE": 35,
        "LOGOS • MOMENTUM": 35,
        "LOGOS • VOLATILITY": 25,
        "LOGOS • PRICE ACTION": 25,
        "DIRECTION DOMINATOR": 200,
        "DI DOMINATOR": 50,
        "FUTURE SIGHT • CANDLE DOMINANCE": 30,
        "FUTURE SIGHT • MOMENTUM ACCELERATION": 30,
        "FUTURE SIGHT • SWING STRUCTURE": 30,
        "FUTURE SIGHT • WICK REJECTION": 30,
        "FUTURE SIGHT • BREAKOUT PRESSURE": 30,
        "FUTURE SIGHT • REVERSAL / CONTINUATION": 30,
        "MOMENTUM PERSISTENCE": 60,
        "DI FRACTAL CONTINUATION AI": 60,
        "BUYER vs SELLER DOMINANCE AI": 150,
        "AI SUPER X": 300,
        "ZigZag": 40,
        "APEX • ADAPTIVE MARKET MODEL": 800,
    }
    # 1,560 legacy-engine points (including the 40-point ZigZag)
    # plus the separately evaluated 800-point APEX allocation.
    TOTAL_POINTS = 2360

    @staticmethod
    def _clamp(value, low=0.0, high=1.0):
        return max(low, min(high, float(value)))

    def evaluate(self, result, persistence=None):
        if not result.get("ready"):
            return {"signal": "WAIT", "score": 0, "confidence": 0,
                    "win_probability": 50, "reason": result.get("reason", "Waiting for data"),
                    "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY",
                    "score_max": self.TOTAL_POINTS, "raw_score": 0, "score_label": "NOT STRONG", "agreement_total": 0, "active_directional_votes": 0, "scored_vote_total": 0, "wait_vote_count": 0}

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

        # The signed DI gap is the directional authority: +DI above -DI = CALL;
        # -DI above +DI = PUT. Momentum can warn of a coming reversal, but it
        # cannot steal the winner before the DI lines actually cross.
        plus_di, minus_di = v.get("plus_di"), v.get("minus_di")
        plus_di_prev = v.get("plus_di_prev")
        minus_di_prev = v.get("minus_di_prev")
        plus_line_change = (float(plus_di) - float(plus_di_prev)
                            if plus_di is not None and plus_di_prev is not None else None)
        minus_line_change = (float(minus_di) - float(minus_di_prev)
                             if minus_di is not None and minus_di_prev is not None else None)
        spread = plus_di - minus_di if plus_di is not None and minus_di is not None else None
        momentum_edge = (minus_line_change - plus_line_change
                         if minus_line_change is not None and plus_line_change is not None else None)
        di_reversal_pressure_side = (
            "PUT" if momentum_edge is not None and momentum_edge >= 0.25 and minus_line_change > 0 else
            "CALL" if momentum_edge is not None and momentum_edge <= -0.25 and plus_line_change > 0 else
            "WAIT"
        )
        di_direction_basis = (
            "CURRENT +DI GAP LEADER" if spread is not None and spread >= 3.0 else
            "CURRENT -DI GAP LEADER" if spread is not None and spread <= -3.0 else
            "NO CLEAR WINNER • DI GAP UNDER 3.00"
        )
        di_side = (
            "CALL" if spread is not None and spread >= 3.0 else
            "PUT" if spread is not None and spread <= -3.0 else
            "WAIT"
        )
        spread_prev = v.get("di_spread_prev")
        spread_prev2 = v.get("di_spread_prev2")
        velocity = v.get("di_velocity")
        acceleration = v.get("di_acceleration")
        di_vote_points = self.WEIGHTS["SUPREME DI VOTE"] if di_side != "WAIT" else 0.0
        award("SUPREME DI VOTE", di_side, di_vote_points,
              f"DI LEADER ONLY • {di_vote_points:.0f}/110 | +DI {plus_di} | -DI {minus_di} | "
              f"{di_direction_basis} | actual gap {spread}")

        # DI DOMINATOR: separate 50-point additive vote focused on the visible
        # +DI/-DI lines. It does not alter or replace the existing DI votes.
        leader_line_change = plus_line_change if di_side == "CALL" else minus_line_change if di_side == "PUT" else None
        opposing_line_change = minus_line_change if di_side == "CALL" else plus_line_change if di_side == "PUT" else None
        di_dom_direction = 10.0 if di_side != "WAIT" else 0.0
        gap_now_dom = abs(spread) if spread is not None else 0.0
        gap_prev_dom = abs(spread_prev) if spread_prev is not None else None
        di_dom_separation = 15.0 * self._clamp(gap_now_dom / 25.0) if di_side != "WAIT" else 0.0
        gap_change_dom = (gap_now_dom - gap_prev_dom) if gap_prev_dom is not None else None
        di_dom_widening = (5.0 * self._clamp(max(0.0, gap_change_dom) / 5.0)
                           if di_side != "WAIT" and gap_change_dom is not None else 0.0)
        # Explicitly reward the DI line that is on top when that same line rises;
        # also reward weakening pressure from the opposing line. This distinguishes
        # +DI 4 squares and growing vs +DI 4 squares but falling.
        di_dom_leader_growth = (10.0 * self._clamp(max(0.0, leader_line_change or 0.0) / 3.0)
                                if di_side != "WAIT" and leader_line_change is not None else 0.0)
        di_dom_opponent_fade = (5.0 * self._clamp(max(0.0, -(opposing_line_change or 0.0)) / 3.0)
                                if di_side != "WAIT" and opposing_line_change is not None else 0.0)
        previous_leader = ("CALL" if spread_prev is not None and spread_prev > 0 else
                           "PUT" if spread_prev is not None and spread_prev < 0 else "WAIT")
        crossed_now = di_side in ("CALL", "PUT") and previous_leader in ("CALL", "PUT") and di_side != previous_leader
        di_dom_crossover = 5.0 if crossed_now else 0.0
        di_dom_points = (di_dom_direction + di_dom_separation + di_dom_widening +
                         di_dom_leader_growth + di_dom_opponent_fade + di_dom_crossover)
        award("DI DOMINATOR", di_side, di_dom_points,
              f"+DI {plus_di} ({plus_line_change if plus_line_change is not None else '—'} vs prior) | "
              f"-DI {minus_di} ({minus_line_change if minus_line_change is not None else '—'} vs prior) | "
              f"leader {di_side} | direction {di_dom_direction:.1f}/10 | "
              f"separation {di_dom_separation:.1f}/15 (gap {gap_now_dom:.2f}) | "
              f"leader line growth {di_dom_leader_growth:.1f}/10 | "
              f"opposing line fade {di_dom_opponent_fade:.1f}/5 | "
              f"gap widening {di_dom_widening:.1f}/5 (change {gap_change_dom if gap_change_dom is not None else '—'}) | "
              f"crossover {di_dom_crossover:.1f}/5")

        supreme_side = di_side
        supreme_strength = 0.0
        candle_pressure_side = v.get("supreme_candle_pressure_side", "WAIT")
        velocity_side = "WAIT"
        acceleration_side = "WAIT"
        early_prediction = False
        # Use the most recent confirmed fractal arrow as a persistent
        # directional state. Only confirmed pivots can vote; DI alignment is
        # context only and never vetoes an otherwise confirmed fractal.
        last_arrow_side = v.get("fractal_last_arrow_side")
        last_arrow_age = v.get("fractal_last_arrow_age")
        if last_arrow_side not in ("CALL", "PUT") or last_arrow_age is None:
            fractal_side = "WAIT"
            fractal_points = 0
            fractal_detail = "NO CONFIRMED FRACTAL • provisional arrows receive 0 points"
        else:
            fractal_side = last_arrow_side
            fractal_age = max(0.0, float(last_arrow_age))
            fractal_period = max(2, int(v.get("fractal_period", 2) or 2))
            # Fade old confirmed pivots; stale arrows remain visible but stop voting.
            fractal_full_credit_age = 2.0 * fractal_period + 1.0
            fractal_max_age = 6.0 * fractal_period
            fractal_age_factor = (1.0 if fractal_age <= fractal_full_credit_age else
                                  self._clamp((fractal_max_age - fractal_age) /
                                              (fractal_max_age - fractal_full_credit_age)))
            fractal_points = 40.0 * fractal_age_factor
            new_arrow = fractal_age <= fractal_period
            fractal_agrees = fractal_side == di_side
            fractal_detail = (
                f"{'NEW CONFIRMED ARROW — POSSIBLE REVERSAL' if new_arrow else 'LAST CONFIRMED ARROW — PERSISTENT / AGE-DECAYED'} "
                f"• {fractal_side} • arrow age {last_arrow_age} candles • "
                f"age factor {fractal_age_factor:.2f} • "
                f"{'DI ALIGNED' if fractal_agrees else 'DI NOT ALIGNED'} • "
                f"red downward arrow=CALL, green upward arrow=PUT • {fractal_points:.1f}/40"
            )
        # Always initialize this flag: downstream setup-stage and response fields use it
        # even when no confirmed arrow exists.
        fractal_agrees = fractal_side in ("CALL", "PUT") and fractal_side == di_side
        award("Fractal", fractal_side, fractal_points, fractal_detail)

        # ZIGZAG: confirmed swing structure + continuation age. The helper only
        # emits pivots after right-side candles have closed, so provisional turns
        # never score. ZigZag is supporting evidence only: DI remains direction.
        zigzag_structure_side = v.get("zigzag_direction", "WAIT")
        zigzag_pivots = v.get("zigzag_pivots") or []
        zigzag_last_type = v.get("zigzag_last_type")
        zigzag_last_age = v.get("zigzag_last_age")
        zigzag_status = v.get("zigzag_status", "NO CONFIRMED SWINGS")
        zigzag_leg_side = ("CALL" if zigzag_last_type == "LOW" else
                           "PUT" if zigzag_last_type == "HIGH" else "WAIT")
        zigzag_structure_points = 25.0 if (
            di_side in ("CALL", "PUT") and zigzag_structure_side == di_side
        ) else 0.0
        # A fresh confirmed pivot indicates a developing leg in the opposite
        # direction of the pivot type. Fade the continuation credit with age.
        zigzag_continuation_points = 0.0
        if (di_side in ("CALL", "PUT") and zigzag_leg_side == di_side
                and zigzag_last_age is not None):
            zigzag_age = max(0.0, float(zigzag_last_age))
            zigzag_continuation_points = 15.0 * self._clamp((20.0 - zigzag_age) / 17.0)
        zigzag_points = min(40.0, zigzag_structure_points + zigzag_continuation_points)
        zigzag_vote_side = di_side if zigzag_points > 0 else "WAIT"
        award("ZigZag", zigzag_vote_side, zigzag_points,
              f"confirmed swing structure {zigzag_status} • structure "
              f"{zigzag_structure_points:.1f}/25 • last pivot {zigzag_last_type or '—'} "
              f"age {zigzag_last_age if zigzag_last_age is not None else '—'} candles • "
              f"last leg {zigzag_leg_side} • continuation "
              f"{zigzag_continuation_points:.1f}/15 • DI direction {di_side} "
              f"(ZigZag cannot reverse DI)")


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
        award("Bollinger Bands", bb_side, bb_points if bb_side != "WAIT" else 0,
              f"10/1.9 SMA Close | upper {bb_upper} | middle {bb_middle} | lower {bb_lower} | "
              f"position {bb_position} | expanding {bb_expanding} | squeeze {bb_squeeze} | "
              f"failed breakout {bb_false_side or 'none'}")

        # BBW scores volatility expansion/momentum only; DI remains sole direction authority.
        bbw_change = v.get("bbw_change_5_pct")
        bbw_slope_pct = v.get("bbw_slope_pct")
        bbw_acceleration = v.get("bbw_acceleration")
        bbw_expanding = bool(v.get("bbw_expanding", False))
        bbw_accelerating = bool(v.get("bbw_accelerating", False))
        bbw_squeeze = bool(v.get("bbw_squeeze", False))
        bbw_squeeze_release = bool(v.get("bbw_squeeze_release", False))
        bbw_points = 0.0
        if di_side in ("CALL", "PUT") and bbw_expanding and bbw_slope_pct is not None and float(bbw_slope_pct) > 0:
            bbw_points = min(15.0,
                6.0*self._clamp(float(bbw_change or 0.0)/20.0) +
                5.0*self._clamp(float(bbw_slope_pct)/5.0) +
                (2.0 if bbw_accelerating and float(bbw_acceleration or 0.0) > 0 else 0.0) +
                (2.0 if bbw_squeeze_release else 0.0))
        award("Bollinger Bandwidth", di_side if bbw_points > 0 else "WAIT", bbw_points,
              f"BBW(20,2.0) | width {v.get('bbw_width')} | 5-candle change {bbw_change}% | "
              f"slope {bbw_slope_pct}%/candle | accelerating {bbw_accelerating} | "
              f"squeeze {bbw_squeeze} | squeeze release {bbw_squeeze_release} | "
              f"{bbw_points:.1f}/15 expansion/momentum points; DI controls direction")

        # ATR is a non-directional volatility-quality vote. DI still owns CALL/PUT direction.
        atr_ratio = float(v.get("atr_expansion_ratio", 1.0) or 1.0)
        atr_period = int(v.get("atr_period", 14) or 14)
        if atr_ratio <= 0.85:
            atr_points = 0.0
            atr_state = "VERY LOW / CONTRACTING"
        elif atr_ratio < 1.05:
            atr_points = 10.0 * (atr_ratio - 0.85) / 0.20
            atr_state = "BUILDING"
        elif atr_ratio <= 1.40:
            atr_points = 10.0 + 10.0 * (atr_ratio - 1.05) / 0.35
            atr_state = "HEALTHY EXPANSION"
        elif atr_ratio <= 2.00:
            atr_points = 20.0 - 10.0 * (atr_ratio - 1.40) / 0.60
            atr_state = "VERY HIGH — CAUTION"
        else:
            atr_points = 10.0
            atr_state = "EXTREME — CAUTION"
        award("ATR", di_side, atr_points if di_side != "WAIT" else 0.0,
              f"ATR({atr_period}) | expansion x{atr_ratio:.2f} | {atr_state} | "
              f"{atr_points:.1f}/20 volatility-quality points | DI controls direction")

        # Integrated DI Spread Strength 0-100 indicator; converted to its 85-point vote.
        gap_now = abs(spread) if spread is not None else None
        gap_prev = abs(spread_prev) if spread_prev is not None else None
        gap_growth = (gap_now-gap_prev) if gap_now is not None and gap_prev is not None else None
        spread_side = di_side
        spread_strength_score = float(v.get("di_spread_strength", 0.0) or 0.0)
        spread_strength_points = (85.0*self._clamp(spread_strength_score/100.0)
                                  if spread_side != "WAIT" else 0.0)
        spread_state = v.get("di_spread_strength_state", "WAITING")
        spread_components = v.get("di_spread_strength_components", {})
        award("DI Spread Strength", spread_side, spread_strength_points,
              f"DI gap {gap_now:.2f} | previous gap {gap_prev if gap_prev is not None else '—'} | "
              f"gap change {gap_growth if gap_growth is not None else '—'} | "
              f"strength {spread_strength_score:.1f}/100 ({spread_state}) | "
              f"size {spread_components.get('gap_size', 0):.1f}/35 | "
              f"expansion {spread_components.get('expansion', 0):.1f}/25 | "
              f"acceleration {spread_components.get('acceleration', 0):.1f}/15 | "
              f"stability {spread_components.get('stability', 0):.1f}/15 | "
              f"gap retention {spread_components.get('gap_retention', 0):.1f}/10 | "
              f"leader {spread_side}; +DI {plus_di} | -DI {minus_di}")

        vi_plus, vi_minus = v.get("vortex_plus"), v.get("vortex_minus")
        vortex_spread = vi_plus - vi_minus if vi_plus is not None and vi_minus is not None else None
        vortex_early_side = v.get("vortex_projected_side", "WAIT")
        vortex_cross_approaching = bool(v.get("vortex_cross_approaching", False))
        vortex_side_state = "CROSSOVER APPROACHING" if vortex_cross_approaching else "TREND CONFIRMED"
        vortex_raw_side = ("CALL" if vortex_spread is not None and vortex_spread > 0 else
                           "PUT" if vortex_spread is not None and vortex_spread < 0 else "WAIT")
        # Vortex is an independent confirmation of the DI-led setup. Keep its
        # raw side visible in the detail, but only award points when it confirms
        # the DI leader; an opposing Vortex reading is a WAIT vote here and is
        # retained separately by the continuation-duration diagnostics.
        vortex_alignment = ("ALIGNED WITH DI" if vortex_raw_side == di_side else
                            "OPPOSES DI" if vortex_raw_side in ("CALL", "PUT") and di_side in ("CALL", "PUT") else
                            "NO DI LEADER")
        vortex_side = di_side if vortex_raw_side == di_side else "WAIT"
        vortex_points = 50 * self._clamp(abs(vortex_spread) / 0.50) if vortex_side != "WAIT" else 0
        award("Vortex", vortex_side, vortex_points,
              f"VI+ {vi_plus} | VI- {vi_minus} | spread {vortex_spread} | period {v.get('vortex_period', 7)} | "
              f"direction {vortex_side} • {vortex_alignment} | "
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
        aroon_raw_points = (15 * self._clamp(abs(aroon_spread) / 100.0) *
                            (1.0 if widening else 0.8)) if aroon_side != "WAIT" else 0

        hist, previous_hist = v.get("osma_hist"), v.get("osma_hist_prev")
        osma_side = ("CALL" if hist is not None and hist > 0 else
                     "PUT" if hist is not None and hist < 0 else "WAIT")
        strengthening = (hist is not None and previous_hist is not None and
                         ((hist > 0 and hist > previous_hist) or
                          (hist < 0 and hist < previous_hist)))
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
        ema_gap = abs(float(ema9) - float(ema21)) if ema9 is not None and ema21 is not None else 0.0
        ema_scale = max(float(v.get("atr") or 0.0) * 0.25, 1e-9)
        ema_points = 10.0 * self._clamp(ema_gap / ema_scale) if ema_side == di_side and di_side in ("CALL", "PUT") else 0.0
        award("EMA", ema_side, ema_points,
              f"EMA 9 {ema9} | EMA 21 {ema21} | separation {ema_gap} | aligned points {ema_points:.1f}/10")

        macd_hist, macd_hist_prev = v.get("macd_hist"), v.get("macd_hist_prev")
        macd_side = ("CALL" if macd_hist is not None and macd_hist > 0 else
                     "PUT" if macd_hist is not None and macd_hist < 0 else "WAIT")
        macd_strengthening = (macd_hist is not None and macd_hist_prev is not None and
                              ((macd_hist > 0 and macd_hist > macd_hist_prev) or
                               (macd_hist < 0 and macd_hist < macd_hist_prev)))
        macd_points = (10.0 if macd_side == di_side and macd_side in ("CALL", "PUT")
                       else 0.0)
        if macd_points and not macd_strengthening:
            macd_points *= 0.5
        award("MACD", macd_side, macd_points,
              f"MACD histogram {macd_hist} | previous {macd_hist_prev} | strengthening {macd_strengthening} | {macd_points:.1f}/10")

        # SUPREME combines DI-spread momentum, acceleration, DI-spread MACD,
        # Aroon pressure, price ROC, and persistence into one predictor vote.
        reversal_warning = False

        # Three-indicator direction confluence: DI leader establishes direction;
        # Williams %R confirms momentum and Bulls Power confirms buying/selling pressure.
        # ADX main-line magnitude is deliberately not used as a direction source.
        williams = v.get("williams_r")
        williams_prev = v.get("williams_r_prev")
        williams_raw_side = ("CALL" if williams is not None and williams_prev is not None and williams > williams_prev else
                             "PUT" if williams is not None and williams_prev is not None and williams < williams_prev else "WAIT")
        williams_exit = ((williams is not None and williams_prev is not None and williams_prev <= -80 and williams > -80) or
                         (williams is not None and williams_prev is not None and williams_prev >= -20 and williams < -20))

        bulls = v.get("bulls_power")
        bulls_prev = v.get("bulls_power_prev")
        bulls_raw_side = ("CALL" if bulls is not None and bulls > 0 else
                          "PUT" if bulls is not None and bulls < 0 else "WAIT")
        bulls_change = (bulls - bulls_prev) if bulls is not None and bulls_prev is not None else None
        williams_aligned = di_side in ("CALL", "PUT") and williams_raw_side == di_side
        bulls_aligned = di_side in ("CALL", "PUT") and bulls_raw_side == di_side
        three_way_confluence = williams_aligned and bulls_aligned
        confluence_state = ("FULL 3/3" if three_way_confluence else
                            "PARTIAL 2/3" if williams_aligned or bulls_aligned else "NO CONFIRMATION")
        # A lone oscillator confirmation receives half credit; both must agree
        # with the DI leader for full credit. This rewards agreement without
        # allowing either supporting indicator to reverse the DI direction.
        support_factor = 1.0 if three_way_confluence else 0.5

        williams_side = williams_raw_side
        williams_max = self.WEIGHTS["Williams %R"]
        williams_base_points = (williams_max if williams_raw_side in ("CALL", "PUT") and
                                (williams_exit or abs(williams - williams_prev) >= 3.0)
                                else williams_max * 0.5 if williams_raw_side in ("CALL", "PUT") else 0.0)
        williams_points = williams_base_points * (support_factor if williams_aligned else 0.5)
        award("Williams %R", williams_side, williams_points,
              f"Williams %R({v.get('williams_period', 9)}) {williams} | previous {williams_prev} | "
              f"momentum {williams_raw_side} | {confluence_state} with DI {di_side} and Bulls Power | "
              f"confluence multiplier x{support_factor:.1f}")

        bulls_side = bulls_raw_side
        bulls_strengthening = ((bulls_side == "CALL" and bulls_change is not None and bulls_change > 0) or
                               (bulls_side == "PUT" and bulls_change is not None and bulls_change < 0))
        bulls_max = self.WEIGHTS["Bulls Power"]
        bulls_base_points = (bulls_max if bulls_raw_side in ("CALL", "PUT") and bulls_strengthening else
                             bulls_max * 0.5 if bulls_raw_side in ("CALL", "PUT") else 0.0)
        # Bulls Power is an independent 40-point major confirmation vote.
        # DI still owns direction; Williams %R no longer halves this vote when it
        # disagrees or is unavailable. Strongening pressure earns full credit.
        bulls_points = bulls_base_points
        award("Bulls Power", bulls_side, bulls_points,
              f"Bulls Power EMA({v.get('bulls_power_ema_period', 11)}) {bulls} | previous {bulls_prev} | "
              f"pressure {bulls_raw_side} | change {bulls_change} | strengthening {bulls_strengthening} | "
              f"DI leader {di_side} | independent major vote {bulls_points:.1f}/{bulls_max}")

        # SUPREME FLOW DETECTOR: quality confirmation, not a direction generator.
        # It never vetoes an otherwise valid DI/Supreme signal.
        flow_candidate_side = di_side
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

        # LOGOS: four review stages (35/35/25/25 = 120 points). They add confluence points,
        # but never change DI direction or bypass the existing candle-quality block.
        logos_structure = 17.0 * self._clamp(abs(spread or 0.0) / 25.0)
        if velocity is not None and ((di_side == "CALL" and velocity > 0) or
                                     (di_side == "PUT" and velocity < 0)):
            logos_structure += 11.0 * self._clamp(abs(float(velocity)) / 2.5)
        if acceleration is not None and ((di_side == "CALL" and acceleration > 0) or
                                         (di_side == "PUT" and acceleration < 0)):
            logos_structure += 7.0 * self._clamp(abs(float(acceleration)) / 1.5)
        award("LOGOS • MARKET STRUCTURE", di_side, logos_structure if di_side != "WAIT" else 0,
              f"DI gap {abs(spread):.2f} | velocity {velocity} | acceleration {acceleration} | {logos_structure:.1f}/35")

        vortex_velocity = v.get("vortex_velocity")
        vortex_acceleration = v.get("vortex_acceleration")
        logos_momentum = 21.0 * self._clamp(abs(vortex_spread or 0.0) / 0.50)
        if vortex_velocity is not None and ((di_side == "CALL" and vortex_velocity > 0) or
                                            (di_side == "PUT" and vortex_velocity < 0)):
            logos_momentum += 8.0 * self._clamp(abs(float(vortex_velocity)) / 0.10)
        if vortex_acceleration is not None and ((di_side == "CALL" and vortex_acceleration > 0) or
                                                (di_side == "PUT" and vortex_acceleration < 0)):
            logos_momentum += 6.0 * self._clamp(abs(float(vortex_acceleration)) / 0.05)
        logos_momentum = min(35.0, logos_momentum)
        award("LOGOS • MOMENTUM", di_side, logos_momentum if di_side != "WAIT" else 0,
              f"Vortex spread {vortex_spread} | velocity {vortex_velocity} | acceleration {vortex_acceleration} | {logos_momentum:.1f}/35")

        logos_volatility = (12.0 * self._clamp(atr_points / 20.0) +
                            13.0 * self._clamp(bbw_points / 15.0))
        award("LOGOS • VOLATILITY", di_side, logos_volatility if di_side != "WAIT" else 0,
              f"ATR {atr_points:.1f}/20 + bandwidth {bbw_points:.1f}/15 = {logos_volatility:.1f}/25")

        body_ratio = float(v.get("candle_body_ratio") or 0.0)
        wick_ratio = float(v.get("opposing_wick_ratio") or 0.0)
        logos_pattern = 0.0
        if fractal_side == di_side and fractal_side in ("CALL", "PUT"):
            logos_pattern += 15.0 if fractal_points >= 40 else 7.5
        logos_pattern += 10.0 * self._clamp(body_ratio / 0.55) * (1.0 - self._clamp(wick_ratio / 0.82))
        logos_pattern = min(25.0, logos_pattern)
        award("LOGOS • PRICE ACTION", di_side, logos_pattern if di_side != "WAIT" else 0,
              f"Fractal {fractal_side} ({fractal_points}/40) | body {body_ratio:.2f} | opposing wick {wick_ratio:.2f} | {logos_pattern:.1f}/25")

        # DIRECTION DOMINATOR: an additional 200-point directional analysis engine.
        # Six sub-indicators are normalized and averaged into one 200-point vote.
        def signed_side(value):
            try:
                n = float(value)
            except (TypeError, ValueError):
                return "WAIT"
            return "CALL" if n > 0 else "PUT" if n < 0 else "WAIT"

        def norm_abs(value, scale):
            try:
                return self._clamp(abs(float(value)) / max(1e-9, float(scale)))
            except (TypeError, ValueError):
                return 0.0

        dd_components = []

        def add_dd_component(name, side, points, maximum, detail):
            normalized = self._clamp(points / maximum) if maximum else 0.0
            signed = normalized if side == "CALL" else -normalized if side == "PUT" else 0.0
            dd_components.append({
                "name": name, "direction": side or "WAIT",
                "points": round(points, 2), "max_points": maximum,
                "normalized": round(normalized, 4), "signed": round(signed, 4),
                "detail": detail,
            })

        ema9, ema21 = v.get("ema9"), v.get("ema21")
        last_price = v.get("price")
        atr_now = float(v.get("atr") or 0.0)
        ema_gap = (float(ema9) - float(ema21)) if ema9 is not None and ema21 is not None else None
        structure_side = signed_side(ema_gap)
        structure_strength = (
            0.65 * norm_abs(ema_gap, max(atr_now * 0.35, abs(float(last_price or 0)) * 0.000001)) +
            0.35 * (1.0 if last_price is not None and ema21 is not None and
                    ((structure_side == "CALL" and float(last_price) > float(ema21)) or
                     (structure_side == "PUT" and float(last_price) < float(ema21))) else 0.0)
        ) if structure_side != "WAIT" else 0.0
        structure_points = 45.0 * structure_strength
        add_dd_component("STRUCTURE", structure_side, structure_points, 45,
                         f"EMA9 {ema9} vs EMA21 {ema21} | price {last_price} | ATR {atr_now} | trend structure {structure_strength:.2f}")

        bulls_now, bulls_before = v.get("bulls_power"), v.get("bulls_power_prev")
        candle_pressure = v.get("supreme_candle_pressure")
        pressure_signal = (
            0.55 * (float(bulls_now) if bulls_now is not None else 0.0) +
            0.45 * (float(candle_pressure) if candle_pressure is not None else 0.0) *
            max(atr_now, 1e-9)
        )
        pressure_side = signed_side(pressure_signal)
        pressure_strength = (
            0.60 * norm_abs(bulls_now, max(atr_now * 0.35, 1e-9)) +
            0.40 * self._clamp(abs(float(candle_pressure or 0.0)))
        ) if pressure_side != "WAIT" else 0.0
        pressure_points = 40.0 * pressure_strength
        add_dd_component("PRESSURE", pressure_side, pressure_points, 40,
                         f"Bulls Power {bulls_now} (previous {bulls_before}) | candle pressure {candle_pressure}")

        roc_value = v.get("supreme_roc")
        expansion_side = signed_side(roc_value)
        atr_quality = self._clamp((float(v.get("atr_expansion_ratio", 1.0) or 1.0) - 0.85) / 0.75)
        bandwidth_quality = self._clamp(float(v.get("bbw_slope_pct") or 0.0) / 5.0)
        expansion_strength = (0.50 * norm_abs(roc_value, max(float(v.get("supreme_roc_scale") or 0.02), 0.02)) +
                              0.25 * atr_quality + 0.25 * bandwidth_quality)
        expansion_points = 35.0 * expansion_strength if expansion_side != "WAIT" else 0.0
        add_dd_component("EXPANSION", expansion_side, expansion_points, 35,
                         f"Price ROC {roc_value} | ATR expansion x{v.get('atr_expansion_ratio')} | BBW slope {v.get('bbw_slope_pct')}")

        vortex_velocity_now = v.get("vortex_velocity")
        vortex_accel_now = v.get("vortex_acceleration")
        di_velocity_now = v.get("di_velocity")
        momentum_blend = (
            0.40 * float(vortex_velocity_now or 0.0) / 0.10 +
            0.25 * float(vortex_accel_now or 0.0) / 0.05 +
            0.35 * float(di_velocity_now or 0.0) / 2.5
        )
        momentum_side = signed_side(momentum_blend)
        momentum_strength = self._clamp(abs(momentum_blend))
        momentum_points = 30.0 * momentum_strength if momentum_side != "WAIT" else 0.0
        add_dd_component("MOMENTUM", momentum_side, momentum_points, 30,
                         f"Vortex velocity {vortex_velocity_now} | acceleration {vortex_accel_now} | DI velocity {di_velocity_now}")

        williams_now, williams_before = v.get("williams_r"), v.get("williams_r_prev")
        williams_delta = (float(williams_now) - float(williams_before)
                          if williams_now is not None and williams_before is not None else None)
        pullback_side = signed_side(williams_delta)
        candle_side = v.get("candle_direction", "WAIT")
        pullback_alignment = 1.0 if candle_side == pullback_side else 0.55
        extreme_exit = bool(
            williams_before is not None and williams_now is not None and (
                (float(williams_before) <= -80 and float(williams_now) > -80) or
                (float(williams_before) >= -20 and float(williams_now) < -20)
            )
        )
        pullback_recovery = (
            (0.65 * norm_abs(williams_delta, 12.0) +
             0.35 * (1.0 if extreme_exit else 0.0)) * pullback_alignment
            if pullback_side != "WAIT" else 0.0
        )
        pullback_points = 25.0 * pullback_recovery
        add_dd_component("PULLBACK", pullback_side, pullback_points, 25,
                         f"Williams %R {williams_before} → {williams_now} | candle {candle_side} | recovery {pullback_recovery:.2f}")

        persistence_value = v.get("supreme_components", {}).get("di_persistence")
        if persistence_value is None:
            persistence_value = v.get("flow_side") if v.get("flow_side") in ("CALL", "PUT") else 0.0
            persistence_signed = 1.0 if persistence_value == "CALL" else -1.0 if persistence_value == "PUT" else 0.0
        else:
            persistence_signed = float(persistence_value)
        persistence_side = signed_side(persistence_signed)
        efficiency = self._clamp(float(v.get("flow_efficiency_ratio") or 0.0) / 0.60)
        persistence_strength = (0.65 * self._clamp(abs(persistence_signed)) + 0.35 * efficiency)
        persistence_points = 25.0 * persistence_strength if persistence_side != "WAIT" else 0.0
        add_dd_component("PERSISTENCE", persistence_side, persistence_points, 25,
                         f"Price/DI persistence {persistence_value} | efficiency ratio {v.get('flow_efficiency_ratio')}")

        # STRUCTURE is the Direction Dominator's sole directional authority.
        # The other five components can strengthen or weaken confidence, but can
        # never flip CALL to PUT (or PUT to CALL) against the EMA structure.
        dd_weights = {
            "STRUCTURE": 0.50, "PRESSURE": 0.20, "MOMENTUM": 0.15,
            "EXPANSION": 0.10, "PULLBACK": 0.025, "PERSISTENCE": 0.025,
        }
        dd_side = structure_side if structure_side in ("CALL", "PUT") else "WAIT"
        dd_sign = 1.0 if dd_side == "CALL" else -1.0 if dd_side == "PUT" else 0.0
        dd_strength = 0.0
        if dd_side != "WAIT":
            by_name = {x["name"]: x for x in dd_components}
            dd_strength = sum(
                dd_weights[name] * float(by_name[name]["signed"]) * dd_sign
                for name in dd_weights
            )
        dd_average = dd_sign * self._clamp(dd_strength)
        dd_score = 200.0 * self._clamp(dd_strength) if dd_side != "WAIT" else 0.0
        dd_call = dd_score if dd_side == "CALL" else 0.0
        dd_put = dd_score if dd_side == "PUT" else 0.0
        dd_detail = (
            f"STRUCTURE-LED • EMA structure controls direction: {dd_side} • "
            f"weighted confirmation strength {self._clamp(dd_strength):.3f}/1.000 • "
            "weights STRUCTURE 50%, PRESSURE 20%, MOMENTUM 15%, "
            "EXPANSION 10%, PULLBACK 2.5%, PERSISTENCE 2.5% • "
            + " | ".join(
                f'{x["name"]} {x["direction"]} {x["points"]}/{x["max_points"]}'
                for x in dd_components
            )
        )
        award("DIRECTION DOMINATOR", dd_side, dd_score, dd_detail)

        # BUYER vs SELLER DOMINANCE AI: 150-point control assessment.
        # DI determines the directional side; supporting readings measure who backs it.
        def control_unit(value, scale):
            try:
                return max(-1.0, min(1.0, float(value) / max(1e-9, float(scale))))
            except (TypeError, ValueError):
                return 0.0
        control_atr = max(float(v.get("atr") or 0.0), 1e-9)
        di_control = self._clamp(abs(float(spread or 0.0)) / 25.0)
        bulls_now, bears_now = v.get("bulls_power"), v.get("bears_power")
        bull_force_control = control_unit(bulls_now, control_atr * 0.35) if bulls_now is not None else None
        bear_force_control = control_unit(bears_now, control_atr * 0.35) if bears_now is not None else None
        candle_control = self._clamp(float(v.get("supreme_candle_pressure") or 0.0), -1.0, 1.0)
        wick_control = self._clamp(float(v.get("buyer_seller_wick_pressure") or 0.0), -1.0, 1.0)
        volume_control = v.get("buyer_seller_volume_pressure")
        force_control = v.get("buyer_seller_force_index")
        volume_control = self._clamp(float(volume_control), -1.0, 1.0) if volume_control is not None else None
        force_control = self._clamp(float(force_control), -1.0, 1.0) if force_control is not None else None
        control_parts = [
            ("DI LEAD", di_side, 35.0 * di_control, 35.0, f"DI spread {spread}"),
            ("BULLS POWER", signed_side(bull_force_control) if bull_force_control is not None else "WAIT",
             15.0 * abs(bull_force_control) if bull_force_control is not None else 0.0, 15.0,
             f"Bulls Power {bulls_now}"),
            ("BEARS POWER", signed_side(bear_force_control) if bear_force_control is not None else "WAIT",
             15.0 * abs(bear_force_control) if bear_force_control is not None else 0.0, 15.0,
             f"Bears Power {bears_now}"),
            ("CANDLE BODY PRESSURE", signed_side(candle_control), 30.0 * abs(candle_control), 30.0,
             f"closed-candle pressure {candle_control:+.3f}"),
            ("WICK REJECTION", signed_side(wick_control), 20.0 * abs(wick_control), 20.0,
             f"lower-wick buyers vs upper-wick sellers {wick_control:+.3f}"),
        ]
        control_parts.append(("BUY / SELL VOLUME FLOW",
            signed_side(volume_control) if volume_control is not None else "WAIT",
            20.0 * abs(volume_control) if volume_control is not None else 0.0, 20.0,
            f"real broker volume pressure {volume_control:+.3f}" if volume_control is not None
            else "real volume unavailable; no synthetic volume used"))
        control_parts.append(("FORCE INDEX",
            signed_side(force_control) if force_control is not None else "WAIT",
            15.0 * abs(force_control) if force_control is not None else 0.0, 15.0,
            f"close-change × real volume {force_control:+.3f}" if force_control is not None
            else "requires real broker volume; unavailable"))
        control_points = 0.0
        control_opposes = []
        for name, component_side, points, maximum, detail in control_parts:
            if name == "DI LEAD" and di_side in ("CALL", "PUT"):
                control_points += points
            elif component_side == di_side and di_side in ("CALL", "PUT"):
                control_points += points
            elif component_side in ("CALL", "PUT") and di_side in ("CALL", "PUT"):
                control_opposes.append(name + " " + component_side)
        # Derive the consensus direction from independent buyer/seller evidence;
        # the DI LEAD subscore is diagnostic and cannot vote for DI a second time.
        independent_buyer_points = sum(
            points for name, component_side, points, maximum, detail in control_parts
            if name != "DI LEAD" and component_side == "CALL"
        )
        independent_seller_points = sum(
            points for name, component_side, points, maximum, detail in control_parts
            if name != "DI LEAD" and component_side == "PUT"
        )
        control_vote_side = ("CALL" if independent_buyer_points > independent_seller_points else
                             "PUT" if independent_seller_points > independent_buyer_points else "WAIT")
        control_vote_points = max(independent_buyer_points, independent_seller_points)
        control_detail = (
            f"INDEPENDENT CONTROL LEADER {control_vote_side} • "
            f"buyers {independent_buyer_points:.1f}/115; sellers {independent_seller_points:.1f}/115 • "
            f"DI-LED • buyers raw {sum(p for n,s,p,m,d in control_parts if s == 'CALL'):.1f}/150; "
            f"sellers raw {sum(p for n,s,p,m,d in control_parts if s == 'PUT'):.1f}/150 • "
            f"{control_points:.1f}/150 aligned with DI • "
            f"opposition: {', '.join(control_opposes) if control_opposes else 'none'} • " +
            " | ".join(f"{n} {s} {p:.1f}/{m:.0f}: {d}" for n,s,p,m,d in control_parts)
        )
        award("BUYER vs SELLER DOMINANCE AI", control_vote_side, control_vote_points, control_detail)

        # FUTURE SIGHT: six independent 30-completed-candle price-action votes.
        # Each component contributes up to 30 points; neutral readings do not favor either side.
        future_sight = v.get("future_sight", {}) or {}
        future_specs = [
            ("FUTURE SIGHT • CANDLE DOMINANCE", "dominance", "Weighted bullish/bearish candle-body control"),
            ("FUTURE SIGHT • MOMENTUM ACCELERATION", "momentum_acceleration", "Recent 4-candle momentum change versus prior 4 candles"),
            ("FUTURE SIGHT • SWING STRUCTURE", "swing_structure", "Higher-high/higher-low versus lower-high/lower-low progression"),
            ("FUTURE SIGHT • WICK REJECTION", "wick_rejection", "Lower-wick buyer rejection versus upper-wick seller rejection"),
            ("FUTURE SIGHT • BREAKOUT PRESSURE", "breakout_pressure", "Close location and pressure near the prior range boundary"),
            ("FUTURE SIGHT • REVERSAL / CONTINUATION", "reversal_continuation", "Recent reversal evidence versus directional continuation"),
        ]
        for vote_name, metric_key, description in future_specs:
            signed = float(future_sight.get(metric_key, 0.0) or 0.0)
            fs_side = "CALL" if signed >= 0.12 else "PUT" if signed <= -0.12 else "WAIT"
            fs_points = 30.0 * self._clamp(abs(signed)) if fs_side != "WAIT" else 0.0
            award(vote_name, fs_side, fs_points,
                  f"{description} | signed {signed:+.3f} | {fs_points:.1f}/30 | "
                  f"{future_sight.get('candles_used', 0)}/30 completed candles")

        # MOMENTUM PERSISTENCE: additive 60-point scored vote.
        # MPI is a continuation-strength score, not a win probability. It never
        # changes direction; only a live DI+Fractal event supplies its side.
        persistence = persistence or {}
        mpi_value = persistence.get("mpi")
        # Score the live MPI diagnostic continuously when its direction agrees
        # with the current DI leader. A fresh crossover+fractal event remains
        # required for the optional TAKE gate, but must not suppress the 60-point
        # diagnostic vote between setup events.
        reported_mpi_direction = persistence.get("direction")
        mpi_direction = (reported_mpi_direction
                         if reported_mpi_direction in ("CALL", "PUT")
                         and reported_mpi_direction == di_side else "WAIT")
        try:
            mpi_value = float(mpi_value) if mpi_value is not None else 0.0
        except (TypeError, ValueError):
            mpi_value = 0.0
        mpi_points = (self.WEIGHTS["MOMENTUM PERSISTENCE"] *
                      self._clamp(mpi_value / 100.0)
                      if mpi_direction in ("CALL", "PUT") else 0.0)
        award("MOMENTUM PERSISTENCE", mpi_direction, mpi_points,
              f"MPI {mpi_value:.1f}/100 • {mpi_points:.1f}/60 points • "
              f"fresh setup={bool(persistence.get('trigger'))} • "
              f"take={bool(persistence.get('take'))} • "
              f"regime hit rate={persistence.get('regime_hit_rate')} • "
              "live MPI diagnostic scored only in agreement with DI; not a win probability")

        # DI FRACTAL CONTINUATION AI: its own additive 60-point allocation.
        # The learned model's output is supplied by the candle-analysis layer;
        # until a trained-model verdict is available this vote stays WAIT (0/60).
        ai = v.get("di_fractal_ai", {}) or {}
        ai_side = ai.get("direction") if ai.get("trigger") else "WAIT"
        if (ai_side not in ("CALL", "PUT") or ai_side != di_side
                or not (ai.get("trained") or ai.get("provisional"))):
            ai_side = "WAIT"
        try:
            ai_probability = float(ai.get("p_continue")) if ai.get("p_continue") is not None else 0.0
        except (TypeError, ValueError):
            ai_probability = 0.0
        ai_points = (60.0 * self._clamp(ai_probability)
                     if ai_side in ("CALL", "PUT") and ai.get("take") else 0.0)
        if ai.get("provisional") and not ai.get("trained"):
            ai_points = min(30.0, ai_points)
        award("DI FRACTAL CONTINUATION AI", ai_side, ai_points,
              f"learned DI-crossover + confirmed-fractal continuation probability "
              f"{ai_probability:.1%} • {ai_points:.1f}/60 • "
              f"events={ai.get('events', 0)} • trained={bool(ai.get('trained'))} • "
              f"provisional={bool(ai.get('provisional'))} • "
              f"trigger={bool(ai.get('trigger'))} • take={bool(ai.get('take'))} • "
              f"{ai.get('status', 'model verdict unavailable')}")

        projection_delta = (velocity or 0.0) + 0.5 * (acceleration or 0.0)
        projected_spread = (spread + projection_delta) if spread is not None else None
        spread_now = spread
        spread_before = v.get("di_spread_prev")
        widening_di = ((di_side == "CALL" and velocity is not None and velocity > 0) or
                       (di_side == "PUT" and velocity is not None and velocity < 0))
        wide_x = spread_now is not None and abs(spread_now) >= 15

        # WIDE X MOMENTUM FORECAST: quantify the force behind the DI leader.
        # This is a directional momentum index, not a forecast of price distance
        # or a calibrated win probability. DI sign owns CALL/PUT direction.
        # Balanced 100-point force model. The DI leader's own slope now earns
        # direct credit instead of acting as a blanket pass/fail cap.
        gap_size_component = 20.0 * self._clamp(abs(spread_now or 0.0) / 30.0)
        velocity_aligned = (velocity is not None and di_side in ("CALL", "PUT") and
                            ((di_side == "CALL" and velocity > 0) or
                             (di_side == "PUT" and velocity < 0)))
        acceleration_aligned = (acceleration is not None and di_side in ("CALL", "PUT") and
                                ((di_side == "CALL" and acceleration > 0) or
                                 (di_side == "PUT" and acceleration < 0)))
        velocity_component = 15.0 * self._clamp(abs(float(velocity or 0.0)) / 4.0) if velocity_aligned else 0.0
        acceleration_component = 10.0 * self._clamp(abs(float(acceleration or 0.0)) / 2.5) if acceleration_aligned else 0.0
        volatility_component = 5.0 * self._clamp((float(v.get("atr_expansion_ratio", 1.0) or 1.0) - 0.85) / 0.75)
        # SUPER X direction is owned by the DI line that is currently on top.
        # Calculate the leader slope before using it in the point model.
        plus_di_prev = v.get("plus_di_prev")
        minus_di_prev = v.get("minus_di_prev")
        plus_di_change = (float(plus_di) - float(plus_di_prev)
                          if plus_di is not None and plus_di_prev is not None else None)
        minus_di_change = (float(minus_di) - float(minus_di_prev)
                           if minus_di is not None and minus_di_prev is not None else None)
        leader_di_change = (plus_di_change if di_side == "CALL" else
                            minus_di_change if di_side == "PUT" else None)
        leader_di_rising = leader_di_change is not None and leader_di_change > 0
        # Score the top DI line against the same adaptive movement scale used
        # by the indicator engine. A fixed 1.5-point threshold was too blunt:
        # normal DI rises often earned almost none of the leader's 30 points.
        # This keeps the score responsive across symbols and timeframes without
        # rewarding a falling leader.
        leader_slope_scale = max(
            0.25, float(v.get("supreme_velocity_scale") or 0.75)
        )
        leader_slope_strength = (
            abs(float(leader_di_change or 0.0)) / (1.5 * leader_slope_scale)
        )
        leader_di_component = (
            30.0 * self._clamp(leader_slope_strength)
            if leader_di_rising else 0.0
        )
        confluence_component = 20.0 if three_way_confluence else 10.0 if (williams_aligned or bulls_aligned) else 0.0
        wide_x_momentum_score = round(self._clamp(
            gap_size_component + velocity_component + acceleration_component +
            volatility_component + leader_di_component + confluence_component, 0.0, 100.0), 1)
        momentum_fading = (di_side in ("CALL", "PUT") and velocity is not None and
                           not velocity_aligned)
        if di_side == "WAIT":
            wide_x_momentum_state = "NO DI DIRECTION"
        elif momentum_fading:
            wide_x_momentum_state = "FADING"
        elif wide_x_momentum_score >= 80 and wide_x:
            wide_x_momentum_state = "EXPLOSIVE / STRONG"
        elif wide_x_momentum_score >= 60:
            wide_x_momentum_state = "STRONG / BUILDING"
        elif wide_x_momentum_score >= 35:
            wide_x_momentum_state = "MODERATE"
        else:
            wide_x_momentum_state = "WEAK"
        wide_x_momentum = {
            "direction": di_side,
            "score": wide_x_momentum_score,
            "state": wide_x_momentum_state,
            "wide_x": bool(wide_x),
            "gap": round(abs(spread_now), 3) if spread_now is not None else None,
            "gap_velocity": round(float(velocity), 4) if velocity is not None else None,
            "gap_acceleration": round(float(acceleration), 4) if acceleration is not None else None,
            "velocity_aligned": bool(velocity_aligned),
            "acceleration_aligned": bool(acceleration_aligned),
            "williams_r_confirms": bool(williams_aligned),
            "bulls_power_confirms": bool(bulls_aligned),
            "three_indicator_confluence": bool(three_way_confluence),
            "projected_next_candle_gap": round(projected_spread, 3) if projected_spread is not None else None,
            "components": {
                "gap_size": round(gap_size_component, 1),
                "leading_di_slope": round(leader_di_component, 1),
                "gap_expansion": round(velocity_component, 1),
                "acceleration": round(acceleration_component, 1),
                "volatility": round(volatility_component, 1),
                "momentum_confirmation": round(confluence_component, 1),
            },
            "note": "Directional force index only; not expected pips, price distance, or win probability."
        }

        # AI SUPER X: high-weight selected-timeframe DI continuation verdict.
        # 300 points scale directly with the measured wide-X force score.
        # Direction always follows the upper DI line (+DI=CALL, -DI=PUT).
        # A non-rising leader loses the dedicated slope points, but the other
        # measured force components still count. Direction remains DI-owned.
        if di_side in ("CALL", "PUT") and not leader_di_rising:
            wide_x_momentum["state"] = "WEAK • LEADING DI LINE NOT RISING"
        super_x_side = di_side
        # A falling leading DI line is a material continuation risk even when
        # gap/volatility/confluence readings remain elevated. Apply a clear
        # 35% points haircut while preserving DI as the direction authority.
        super_x_points = (self.WEIGHTS["AI SUPER X"] * (wide_x_momentum_score / 100.0)
                          * (1.0 if leader_di_rising else 0.65)
                          if super_x_side in ("CALL", "PUT") else 0.0)
        selected_tf_seconds = int(v.get("selected_timeframe_seconds") or v.get("reference_trade_duration_seconds") or 0)
        measured_hold_seconds = v.get("di_expected_hold_seconds")
        # Track whether the DI gap is opening or closing against the current
        # leader. A closing gap shortens the usable window; it must never be
        # reported as a full-timeframe continuation by default.
        gap_now_for_hold = abs(float(spread_now)) if spread_now is not None else 0.0
        gap_velocity_for_hold = float(velocity or 0.0)
        gap_closing = (
            (di_side == "CALL" and gap_velocity_for_hold < 0) or
            (di_side == "PUT" and gap_velocity_for_hold > 0)
        )
        gap_closing_rate = abs(gap_velocity_for_hold) if gap_closing else 0.0
        if measured_hold_seconds is not None:
            estimated_hold = max(0.0, float(measured_hold_seconds))
        elif selected_tf_seconds > 0:
            # Estimate a conservative fraction of the selected window from
            # SUPER X's measured force score. This is a heuristic horizon,
            # not a calibrated probability or guarantee.
            estimated_hold = selected_tf_seconds * self._clamp(wide_x_momentum_score / 100.0)
            if gap_closing and gap_now_for_hold > 0:
                # Penalize a shrinking DI separation in proportion to how
                # quickly the leader's advantage is being erased.
                closing_pressure = self._clamp(
                    gap_closing_rate * max(1, selected_tf_seconds) / gap_now_for_hold
                )
                estimated_hold *= (1.0 - 0.70 * closing_pressure)
        else:
            estimated_hold = 0.0
        super_x_hold_seconds = (
            max(1, int(round(estimated_hold)))
            if measured_hold_seconds is not None and estimated_hold > 0 else
            min(selected_tf_seconds, max(1, int(round(estimated_hold))))
            if selected_tf_seconds > 0 and estimated_hold > 0 else 0
        )
        if selected_tf_seconds > 0 and wide_x_momentum_score < 60:
            # A WEAK verdict is explicitly a shorter-duration signal.
            super_x_hold_seconds = min(
                super_x_hold_seconds or selected_tf_seconds,
                max(1, int(round(selected_tf_seconds * max(0.20, wide_x_momentum_score / 100.0))))
            )
        if super_x_side == "WAIT":
            super_x_verdict = "WAIT • DI LINES TIED / UNAVAILABLE"
        elif not leader_di_rising:
            super_x_verdict = f"{di_side} WEAK • LEADING DI LINE IS NOT RISING"
        elif wide_x_momentum_score >= 80 and wide_x:
            super_x_verdict = f"{di_side} STRONG • CONTINUATION FAVORED"
        elif wide_x_momentum_score >= 60:
            super_x_verdict = f"{di_side} MODERATE • CONTINUATION POSSIBLE"
        else:
            super_x_verdict = f"{di_side} WEAK • WAIT FOR CONFIRMATION"
        wide_x_momentum.update({
            "verdict": super_x_verdict,
            "selected_timeframe_seconds": selected_tf_seconds or None,
            "expected_hold_seconds": super_x_hold_seconds or None,
            "points": round(super_x_points, 1),
            "max_points": self.WEIGHTS["AI SUPER X"],
            "strength_label": "STRONG" if leader_di_rising and wide_x_momentum_score >= 80 else "MODERATE" if leader_di_rising and wide_x_momentum_score >= 60 else "WEAK",
            "leading_di_line": "+DI" if di_side == "CALL" else "-DI" if di_side == "PUT" else None,
            "leading_di_change": round(leader_di_change, 4) if leader_di_change is not None else None,
            "leading_di_rising": bool(leader_di_rising),
        })
        award("AI SUPER X", super_x_side, super_x_points,
              f"{super_x_verdict} • force {wide_x_momentum_score}/100 • "
              f"selected timeframe {selected_tf_seconds or 'unknown'}s • "
              f"estimated useful window {super_x_hold_seconds or 'not established'}s • "
              f"DI gap {spread_now} • velocity {velocity} • acceleration {acceleration}")

        if di_side == "WAIT":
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

        # FINAL JUDGMENT: consensus measures agreement among qualifying
        # directional votes only. WAIT/abstentions remain visible diagnostics,
        # but are not votes against either side and must not dilute consensus.
        # A directional vote qualifies only when it earns at least 25% of its
        # own maximum points in its declared direction.
        side = di_side
        # APEX remains visible as a diagnostic row for compatibility, but its
        # 800-point model budget is external to this engine and contributes
        # zero points here. The Generate route uses DI for direction.
        votes.append({
            "indicator": "APEX • ADAPTIVE MARKET MODEL",
            "direction": "WAIT",
            "points": 0.0,
            "max_points": 0,
            "detail": "DI direction/duration architecture: APEX is diagnostic only; no direction authority or scoring contribution.",
        })

        # Consensus counts independent directional evidence plus the primary
        # DI authority. DI-derived spread/strength, ATR/volatility, LOGOS,
        # MPI and Super X remain continuation diagnostics; they cannot vote
        # for DI merely because their points were assigned to the DI side.
        consensus_indicators = {
            "SUPREME DI VOTE", "Fractal", "Vortex", "Williams %R", "Bulls Power",
            "DIRECTION DOMINATOR", "BUYER vs SELLER DOMINANCE AI",
            "FUTURE SIGHT • CANDLE DOMINANCE",
            "FUTURE SIGHT • MOMENTUM ACCELERATION",
            "FUTURE SIGHT • SWING STRUCTURE",
            "FUTURE SIGHT • WICK REJECTION",
            "FUTURE SIGHT • BREAKOUT PRESSURE",
            "FUTURE SIGHT • REVERSAL / CONTINUATION",
        }
        qualifying_votes = [
            vote for vote in votes
            if vote["indicator"] in consensus_indicators
            and vote["indicator"] != "SUPREME DI VOTE"
            and vote["direction"] in ("CALL", "PUT")
            and vote["max_points"] > 0
            and vote["points"] >= 0.25 * vote["max_points"]
        ]
        # The DI leader is the direction anchor, not independent confirmation.
        # Excluding it prevents a DI-only setup from inflating its own consensus.
        call_votes = sum(1 for vote in qualifying_votes if vote["direction"] == "CALL")
        put_votes = sum(1 for vote in qualifying_votes if vote["direction"] == "PUT")
        denominator_votes = len(votes)
        aligned = call_votes if side == "CALL" else put_votes if side == "PUT" else 0
        active_votes = len(qualifying_votes)
        raw_score = round(max(call, put), 1)
        weighted_score = round(self._clamp(raw_score, 0, self.TOTAL_POINTS) * 100.0 / self.TOTAL_POINTS, 1)
        score = round(aligned * 100.0 / active_votes, 1) if active_votes > 0 and side != "WAIT" else 0.0
        minimum_independent_confirmations = 3
        independent_confirmation_blocked = bool(
            side in ("CALL", "PUT") and active_votes < minimum_independent_confirmations
        )
        wait_votes = sum(1 for vote in votes if vote["direction"] == "WAIT")
        vote_margin = round(abs(call - put), 1)

        # Future Sight conflict check: a directional judgment is not cleared when
        # at least two of its six completed-candle votes oppose the leader and
        # opposition is tied with or exceeds aligned Future Sight votes.
        fs_votes = [vote for vote in qualifying_votes if vote["indicator"].startswith("FUTURE SIGHT")]
        fs_aligned = sum(1 for vote in fs_votes if vote["direction"] == side)
        fs_opposing = sum(1 for vote in fs_votes if vote["direction"] in ("CALL", "PUT") and vote["direction"] != side)
        future_sight_conflict_blocked = bool(
            side in ("CALL", "PUT") and fs_opposing >= 2 and fs_opposing >= fs_aligned
        )
        conflict_warnings = []
        if future_sight_conflict_blocked:
            conflict_warnings.append(
                f"FUTURE SIGHT CONFLICT: {fs_opposing}/6 votes oppose {side}; "
                f"only {fs_aligned}/6 support it"
            )
        if spread_strength_score < 40:
            conflict_warnings.append(
                f"DI SPREAD IS WEAK: {spread_strength_score:.1f}/100; "
                "leader exists but separation/follow-through is not established"
            )
        if dd_score < 80:
            conflict_warnings.append(
                f"DIRECTION DOMINATOR IS WEAK: {dd_score:.1f}/200; "
                "its six sub-readings provide limited net directional support"
            )
        ai_status = (v.get("di_fractal_ai", {}) or {}).get("status", "")
        if not (v.get("di_fractal_ai", {}) or {}).get("trained"):
            conflict_warnings.append(
                "DI FRACTAL CONTINUATION AI NOT TRAINED: " + str(ai_status or "waiting for real resolved setups")
            )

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
        # Early crossover prediction is informational only; it cannot override the averaged vote result.
        # DI carry-through gate: don't issue a direction if the measured
        # one-candle DI projection says the current leader is about to lose
        # its advantage. A small pullback is tolerated; near-erasure or a
        # projected crossover is not. This is a forecast guard, not a new vote.
        projection_delta = (velocity or 0.0) + 0.5 * (acceleration or 0.0)
        projected_spread = (spread + projection_delta) if spread is not None else None
        opposing_projection = (spread is not None and spread != 0 and
                                projection_delta * spread < 0)
        di_carry_through_blocked = bool(
            di_side in ("CALL", "PUT") and side == di_side and
            opposing_projection and projected_spread is not None and
            (projected_spread * spread <= 0 or
             abs(projected_spread) < max(1.0, 0.25 * abs(spread)))
        )
        signal_threshold = 60
        signal = (side if side != "WAIT" and score >= signal_threshold
                  and not independent_confirmation_blocked
                  and not blocked and not di_carry_through_blocked
                  and not future_sight_conflict_blocked else "WAIT")
        if signal == "WAIT" and independent_confirmation_blocked:
            reason = (f"WAIT: only {active_votes}/{minimum_independent_confirmations} independent directional "
                      "confirmations qualified; DI direction alone cannot trigger a signal")
        elif signal == "WAIT" and blocked:
            reason = "WAIT: candle-quality/fakeout protection blocked this setup; score remains informational"
        elif signal == "WAIT" and future_sight_conflict_blocked:
            reason = (f"WAIT: Future Sight conflict — {fs_opposing}/6 completed-candle votes oppose "
                      f"{side}, versus {fs_aligned}/6 aligned; wait for the candle evidence to resolve")
        elif signal == "WAIT" and di_carry_through_blocked:
            reason = (f"WAIT: DI carry-through failed; {di_side} lead projects to "
                      f"{projected_spread:.2f} next candle from {spread:.2f}; "
                      "momentum is fading too sharply to trust continuation")
        elif signal == "WAIT":
            reason = f"WAIT: {aligned}/{active_votes} directional votes agree ({score}/100 consensus; {wait_votes} neutral/WAIT); weighted strength {weighted_score}/100; minimum threshold is {signal_threshold}"
        else:
            reason = f"{aligned}/{active_votes} directional votes agree on {side} ({score}/100 consensus; {wait_votes} neutral/WAIT excluded); weighted strength {weighted_score}/100"


        confidence = round(score)
        win_probability = max(50, min(85, round(50 + max(0, score - 55) * 0.6))) if signal != "WAIT" else 50
        return {
            "signal": signal, "setup_stage": setup_stage,
            "di_direction": di_side, "di_direction_basis": di_direction_basis, "di_reversal_pressure_side": di_reversal_pressure_side, "di_spread": spread_now,
            "di_spread_strength": round(spread_strength_score, 2),
            "di_spread_strength_points": round(spread_strength_points, 2),
            "di_spread_state": spread_state,
            "di_spread_strength_warning": (spread_strength_score < 40),
            "future_sight_conflict_blocked": future_sight_conflict_blocked,
            "independent_confirmation_blocked": independent_confirmation_blocked,
            "minimum_independent_confirmations": minimum_independent_confirmations,
            "future_sight_aligned_votes": fs_aligned,
            "future_sight_opposing_votes": fs_opposing,
            "conflict_warnings": conflict_warnings,
            "di_widening": widening_di, "wide_x": bool(wide_x),
            "wide_x_momentum": wide_x_momentum,
            "di_carry_through_blocked": di_carry_through_blocked,
            "di_projected_next_candle_spread": (round(projected_spread, 3) if projected_spread is not None else None),
            "fractal_confirms_di": fractal_agrees,
            "score": score, "consensus_score": score, "weighted_score": weighted_score, "confidence": confidence,
            "direction_dominator": {"signal": dd_side, "call_points": round(dd_call, 1), "put_points": round(dd_put, 1), "score": round(dd_score, 1), "max_points": 200, "average": round(dd_average, 4), "components": dd_components},
            "score_label": ("DEVIL TRIGGER" if score >= 90 else "EXCELLENT" if score >= 80 else
                            "GREAT" if score >= 75 else "GOOD" if score >= 70 else "NOT STRONG"),
            "raw_score": raw_score, "score_max": self.TOTAL_POINTS,
            "win_probability": win_probability,
            "probability_label": "UNCALIBRATED MODEL ESTIMATE",
            "call_score": round(call * 100.0 / self.TOTAL_POINTS, 1), "put_score": round(put * 100.0 / self.TOTAL_POINTS, 1),
            "raw_call_score": round(call, 1), "raw_put_score": round(put, 1),
            "score_threshold": signal_threshold, "early_prediction": bool(early_prediction and side == supreme_side and side != di_side),
            "directional_margin": vote_margin,
            "call_raw_points": round(call, 1), "put_raw_points": round(put, 1),
            "vote_method": "PRIMARY_DI_PLUS_INDEPENDENT_DIRECTIONAL_CONFIRMATIONS",
            "consensus_vote_indicators": [vote["indicator"] for vote in qualifying_votes],
            "diagnostic_only_vote_indicators": [
                vote["indicator"] for vote in votes
                if vote["indicator"] not in consensus_indicators
            ],
            "agreement_count": aligned, "agreement_total": active_votes,
            "qualifying_directional_votes": active_votes,
            "consensus_denominator": active_votes,
            "configured_vote_total": denominator_votes,
            "vote_agreement_minimum_points_ratio": 0.25,
            "consensus_excludes_primary_di_anchor": True,
            "scored_vote_total": len(votes), "wait_vote_count": wait_votes,
            "call_agreement_count": call_votes, "put_agreement_count": put_votes,
            "active_directional_votes": active_votes,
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
            "future_sight": future_sight,
            "votes": votes, "automatic_execution": False, "mode": "SIGNAL_ONLY",
            "bollinger_dynamic_adjustment": 0,
            "bollinger_adjustment_side": "WAIT",
            "bollinger_squeeze": bb_squeeze,
            "bollinger_expanding": bb_expanding,
            "bollinger_false_breakout_side": bb_false_side,
            "bbw_expanding": bbw_expanding, "bbw_accelerating": bbw_accelerating,
            "bbw_squeeze": bbw_squeeze, "bbw_squeeze_release": bbw_squeeze_release,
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
                         "bollinger_period", "bollinger_deviation", "bbw_period",
                         "bbw_deviation", "bbw_expansion_lookback",
                         "bbw_momentum_smoothing", "bbw_squeeze_lookback",
                         "atr_period") if k in v},
        }
