class DMCSignalEngine:
    """Independent 100-point weighted confluence engine; signal-only."""

    WEIGHTS = {
        "ADX DI direction / strength": 8,
        "DI separation": 7,
        "DI velocity": 6,
        "DI acceleration": 4,
        "Fractal": 20,
        "Aroon Up / Down": 20,
        "OsMA": 15,
        "Vortex": 10,
        "Williams Alligator": 10,
        "Bollinger Bands": 10,
    }

    @staticmethod
    def _clamp(value, low=0.0, high=1.0):
        return max(low, min(high, float(value)))

    def evaluate(self, result):
        if not result.get("ready"):
            return {"signal": "WAIT", "score": 0, "confidence": 0,
                    "win_probability": 50, "reason": result.get("reason", "Waiting for data"),
                    "votes": [], "automatic_execution": False, "mode": "SIGNAL_ONLY"}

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
            votes.append({"indicator": name, "direction": side or "WAIT",
                          "points": points, "max_points": self.WEIGHTS[name],
                          "detail": detail})

        # ADX/DI is scored as four independent components. No directional
        # margin or indicator-agreement gate blocks the accumulated score.
        plus_di, minus_di = v.get("plus_di"), v.get("minus_di")
        spread = plus_di - minus_di if plus_di is not None and minus_di is not None else None
        di_side = ("CALL" if spread is not None and spread > 0 else
                   "PUT" if spread is not None and spread < 0 else "WAIT")
        adx = v.get("adx") or 0.0
        award("ADX DI direction / strength", di_side,
              8 * self._clamp(adx / 25.0) if di_side != "WAIT" else 0,
              f"+DI {plus_di} | -DI {minus_di} | ADX {adx}")
        award("DI separation", di_side,
              7 * self._clamp(abs(spread or 0.0) / 25.0) if di_side != "WAIT" else 0,
              f"DI spread {spread}; wider separation earns more")
        velocity, acceleration = v.get("di_velocity"), v.get("di_acceleration")
        velocity_side = ("CALL" if velocity is not None and velocity > 0 else
                         "PUT" if velocity is not None and velocity < 0 else "WAIT")
        acceleration_side = ("CALL" if acceleration is not None and acceleration > 0 else
                             "PUT" if acceleration is not None and acceleration < 0 else "WAIT")
        award("DI velocity", velocity_side,
              6 * self._clamp(abs(velocity or 0.0) / 2.5) if velocity_side != "WAIT" else 0,
              f"DI spread change per candle {velocity}")
        award("DI acceleration", acceleration_side,
              4 * self._clamp(abs(acceleration or 0.0) / 1.5) if acceleration_side != "WAIT" else 0,
              f"Change in DI velocity {acceleration}")

        # User-defined fractal mapping: upper arrow bearish, lower arrow bullish.
        fractal_side = "PUT" if v.get("fractal_up_arrow") else (
                       "CALL" if v.get("fractal_down_arrow") else "WAIT")
        award("Fractal", fractal_side, 20 if fractal_side != "WAIT" else 0,
              "Setting 3; confirmed pivot; up arrow=PUT/bearish, down arrow=CALL/bullish")

        # Aroon receives points for direction/separation and independently
        # for an expanding spread; no crossover gate is applied.
        au, ad = v.get("aroon_up"), v.get("aroon_down")
        aroon_spread = au - ad if au is not None and ad is not None else None
        previous_spread = v.get("aroon_spread_prev")
        aroon_side = ("CALL" if aroon_spread is not None and aroon_spread > 0 else
                      "PUT" if aroon_spread is not None and aroon_spread < 0 else "WAIT")
        widening = (aroon_spread is not None and previous_spread is not None and
                    abs(aroon_spread) > abs(previous_spread))
        aroon_points = (15 * self._clamp(abs(aroon_spread) / 60.0) +
                        (5 if widening else 0)) if aroon_side != "WAIT" else 0
        award("Aroon Up / Down", aroon_side, aroon_points,
              f"Up {au} | Down {ad} | spread {aroon_spread} | period {v.get('aroon_period')} | widening {widening}")

        # OsMA sign contributes 15; strengthening momentum contributes 10.
        hist, previous_hist = v.get("osma_hist"), v.get("osma_hist_prev")
        osma_side = ("CALL" if hist is not None and hist > 0 else
                     "PUT" if hist is not None and hist < 0 else "WAIT")
        strengthening = (hist is not None and previous_hist is not None and
                         ((hist > 0 and hist > previous_hist) or
                          (hist < 0 and hist < previous_hist)))
        osma_points = (10 + (5 if strengthening else 0)) if osma_side != "WAIT" else 0
        award("OsMA", osma_side, osma_points,
              f"Histogram {hist} | previous {previous_hist} | adaptive settings {v.get('osma_fast')}/{v.get('osma_slow')}/{v.get('osma_signal_period')}")

        # Vortex period 9: VI+ above VI- votes CALL; VI- above VI+ votes PUT.
        # The absolute VI spread controls points: narrow = weak, wide = strong.
        vi_plus, vi_minus = v.get("vortex_plus"), v.get("vortex_minus")
        vortex_spread = (vi_plus - vi_minus if vi_plus is not None and vi_minus is not None else None)
        vortex_side = ("CALL" if vortex_spread is not None and vortex_spread > 0 else
                       "PUT" if vortex_spread is not None and vortex_spread < 0 else "WAIT")
        vortex_points = (10 * self._clamp(abs(vortex_spread) / 0.50) if vortex_side != "WAIT" else 0)
        award("Vortex", vortex_side, vortex_points,
              f"VI+ {vi_plus} | VI- {vi_minus} | spread {vortex_spread} | period {v.get('vortex_period', 9)} | wider spread = stronger vote")
        # Bollinger Bands: 10-point directional vote, plus a bounded market-regime
        # adjustment to the side total. A squeeze is a breakout watch, not a direction.
        bb_upper, bb_middle, bb_lower = (v.get("bollinger_upper"), v.get("bollinger_middle"),
                                         v.get("bollinger_lower"))
        price = v.get("bollinger_close", v.get("price"))
        middle_slope = v.get("bollinger_middle_slope")
        bb_position = v.get("bollinger_position", "WARMING_UP")
        bb_side = "WAIT"
        if price is not None and bb_middle is not None and middle_slope is not None:
            if bb_position == "ABOVE_UPPER":
                bb_side = "CALL"
            elif bb_position == "BELOW_LOWER":
                bb_side = "PUT"
            elif price > bb_middle and middle_slope > 0:
                bb_side = "CALL"
            elif price < bb_middle and middle_slope < 0:
                bb_side = "PUT"
        bb_false_side = v.get("bollinger_false_breakout_side")
        bb_squeeze = bool(v.get("bollinger_squeeze"))
        bb_expanding = bool(v.get("bollinger_expanding"))
        bb_points = 10 if bb_side != "WAIT" else 0
        award("Bollinger Bands", bb_side, bb_points,
              f"10/1.9 SMA Close | upper {bb_upper} | middle {bb_middle} | lower {bb_lower} | "
              f"position {bb_position} | expanding {bb_expanding} | squeeze {bb_squeeze} | "
              f"false-breakout reversal {bb_false_side or 'none'}")

        # Bounded dynamic adjustment (maximum +/-3 points) modifies the overall
        # directional confluence: expansion +2, middle-band trend alignment +1,
        # while a failed outside-band breakout subtracts 3 from its failed side.
        dynamic_side, dynamic_adjustment = bb_side, 0.0
        if bb_false_side in ("CALL", "PUT"):
            dynamic_side = "PUT" if bb_false_side == "CALL" else "CALL"
            dynamic_adjustment = -3.0
            failed_breakout_side = "CALL" if dynamic_side == "PUT" else "PUT"
            adjustment_detail = f"false breakout: -3 from failed {failed_breakout_side} breakout"
        elif bb_side != "WAIT":
            if bb_expanding and bb_position in ("ABOVE_UPPER", "BELOW_LOWER"):
                dynamic_adjustment += 2.0
            if ((bb_side == "CALL" and price is not None and bb_middle is not None and
                 price > bb_middle and (middle_slope or 0) > 0) or
                (bb_side == "PUT" and price is not None and bb_middle is not None and
                 price < bb_middle and (middle_slope or 0) < 0)):
                dynamic_adjustment += 1.0
            adjustment_detail = ("band expansion +2; middle-band alignment +1"
                                 if dynamic_adjustment == 3 else
                                 "band expansion +2" if dynamic_adjustment == 2 else
                                 "middle-band alignment +1" if dynamic_adjustment == 1 else
                                 "no additional confirmation")
        else:
            adjustment_detail = "squeeze: breakout watch; no directional bonus"
        dynamic_adjustment = self._clamp(dynamic_adjustment, -3.0, 3.0)
        if dynamic_side == "CALL":
            call += dynamic_adjustment
        elif dynamic_side == "PUT":
            put += dynamic_adjustment
        votes.append({"indicator": "Bollinger Dynamic Adjustment",
                      "direction": dynamic_side if dynamic_adjustment else "WAIT",
                      "points": dynamic_adjustment, "max_points": 3,
                      "detail": adjustment_detail})

        # Alligator contributes trend order plus mouth expansion.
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
        alligator_points = (6 + (4 if expanding else 0)) if alligator_side != "WAIT" else 0
        award("Williams Alligator", alligator_side, alligator_points,
              f"Jaw {jaw} | Teeth {teeth} | Lips {lips} | expanding {expanding}")

        score = max(call, put)
        side = "CALL" if call > put else "PUT" if put > call else "WAIT"
        signal = side if score >= 55 else "WAIT"
        confidence = min(100, round(score))
        win_probability = (max(50, min(85, round(50 + max(0, score - 55) * 0.6)))
                           if signal != "WAIT" else 50)
        aligned = sum(1 for vote in votes if vote["direction"] == side) if side != "WAIT" else 0
        return {
            "signal": signal, "score": confidence, "confidence": confidence,
            "win_probability": win_probability,
            "probability_label": "UNCALIBRATED MODEL ESTIMATE",
            "call_score": round(call, 1), "put_score": round(put, 1),
            "score_threshold": 55, "directional_margin": round(abs(call - put), 1),
            "aligned_components": aligned,
            "reason": (f"{aligned}/10 scored components favor {side}; Bollinger market-regime adjustment included"
                       if signal != "WAIT" else
                       f"WAIT: leading side has {round(score, 1)}/55 points; indicators still accumulate independently"),
            "votes": votes, "automatic_execution": False, "mode": "SIGNAL_ONLY",
            "bollinger_dynamic_adjustment": round(dynamic_adjustment, 1),
            "bollinger_adjustment_side": dynamic_side if dynamic_adjustment else "WAIT",
            "bollinger_squeeze": bb_squeeze,
            "bollinger_expanding": bb_expanding,
            "bollinger_false_breakout_side": bb_false_side,
            "settings": {k: v[k] for k in ("fractal_period", "aroon_period", "osma_fast",
                         "osma_slow", "osma_signal_period", "vortex_period",
                         "bollinger_period", "bollinger_deviation") if k in v},
        }
