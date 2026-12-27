"""Pool swim lap analysis and a training-data CSS estimate.

Pure functions over Garmin's raw splits (get_activity_splits: lapDTOs with
nested lengthDTOs). Nothing here calls Garmin.

A lap with distance is one continuous swim between rests; a lap with zero
distance is a rest. Lengths carry the detected stroke (FREESTYLE, DRILL, ...),
strokes and SWOLF. Lengths faster than MAX_PLAUSIBLE_SPEED are treated as
sensor glitches (live: a 175 m "lap" recorded in 1 s) and left out.
"""
import math

MAX_PLAUSIBLE_SPEED = 2.2      # m/s; faster than any human, so a recording error
MIN_CSS_EFFORT_M = 100         # shorter efforts are sprint-biased for a CSS fit
MIN_LONGEST_EFFORT_M = 300     # without a long effort the fit is dominated by short laps


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def pace_per_100m(distance_m, seconds):
    if not distance_m or not seconds or distance_m <= 0 or seconds <= 0:
        return None
    return round(seconds * 100.0 / distance_m, 1)


def format_pace(seconds_per_100m):
    if seconds_per_100m is None:
        return None
    minutes, seconds = divmod(round(seconds_per_100m), 60)
    return f"{minutes}:{seconds:02d}/100m"


def _length(length):
    distance = _num(length.get("distance")) or 0.0
    duration = _num(length.get("duration")) or 0.0
    stroke = length.get("swimStroke")
    plausible = not (distance > 0 and (duration <= 0 or distance / duration > MAX_PLAUSIBLE_SPEED))
    return {
        "distance_m": distance, "duration_s": duration, "stroke": stroke,
        "strokes": _num(length.get("totalNumberOfStrokes")),
        "swolf": _num(length.get("averageSWOLF")), "plausible": plausible,
        "active": distance > 0 and stroke is not None,
    }


def analyze_laps(splits: dict, include_lengths: bool = False) -> dict:
    """Per-lap pace, strokes and SWOLF, plus totals by stroke and workout step."""
    laps_out, by_stroke, by_step = [], {}, {}
    swim_m = swim_s = rest_s = 0.0
    swolf_weighted = swolf_lengths = 0.0
    glitches = []
    for lap in (splits or {}).get("lapDTOs") or []:
        lengths = [_length(x) for x in lap.get("lengthDTOs") or []]
        active = [x for x in lengths if x["active"] and x["plausible"]]
        glitches += [lap.get("lapIndex") for x in lengths if x["active"] and not x["plausible"]]
        lap_duration = _num(lap.get("duration")) or 0.0
        if not active:
            if (_num(lap.get("distance")) or 0) == 0:
                rest_s += lap_duration
                laps_out.append({"lap_number": lap.get("lapIndex"), "type": "rest",
                                 "duration_s": round(lap_duration, 1),
                                 "workout_step_index": lap.get("wktStepIndex")})
            continue
        distance = sum(x["distance_m"] for x in active)
        seconds = sum(x["duration_s"] for x in active)
        strokes = [x["strokes"] for x in active if x["strokes"] is not None]
        swolfs = [x["swolf"] for x in active if x["swolf"]]
        mix = {}
        for x in active:
            mix[x["stroke"]] = mix.get(x["stroke"], 0) + 1
        main_stroke = max(mix, key=mix.get)
        entry = {
            "lap_number": lap.get("lapIndex"), "type": "swim",
            "distance_m": distance, "duration_s": round(seconds, 1),
            "pace_s_per_100m": pace_per_100m(distance, seconds),
            "pace": format_pace(pace_per_100m(distance, seconds)),
            "stroke": main_stroke if len(mix) == 1 else mix,
            "strokes_per_length": round(sum(strokes) / len(strokes), 1) if strokes else None,
            "avg_swolf": round(sum(swolfs) / len(swolfs), 1) if swolfs else None,
            "avg_hr_bpm": lap.get("averageHR"),
            "workout_step_index": lap.get("wktStepIndex"),
        }
        if include_lengths:
            entry["lengths"] = [{k: x[k] for k in ("distance_m", "duration_s", "stroke", "strokes", "swolf")}
                                for x in active]
        laps_out.append(entry)
        swim_m += distance
        swim_s += seconds
        swolf_weighted += sum(swolfs)
        swolf_lengths += len(swolfs)
        for x in active:
            agg = by_stroke.setdefault(x["stroke"], {"distance_m": 0.0, "duration_s": 0.0})
            agg["distance_m"] += x["distance_m"]
            agg["duration_s"] += x["duration_s"]
        step = lap.get("wktStepIndex")
        if step is not None:
            agg = by_step.setdefault(step, {"workout_step_index": step, "reps": 0, "distance_m": 0.0, "duration_s": 0.0})
            agg["reps"] += 1
            agg["distance_m"] += distance
            agg["duration_s"] += seconds

    for agg in list(by_stroke.values()) + list(by_step.values()):
        agg["pace_s_per_100m"] = pace_per_100m(agg["distance_m"], agg["duration_s"])
        agg["pace"] = format_pace(agg["pace_s_per_100m"])
        agg["duration_s"] = round(agg["duration_s"], 1)
    return {
        "summary": {
            "swim_distance_m": swim_m, "swim_time_s": round(swim_s, 1), "rest_time_s": round(rest_s, 1),
            "moving_pace_s_per_100m": pace_per_100m(swim_m, swim_s),
            "moving_pace": format_pace(pace_per_100m(swim_m, swim_s)),
            "avg_swolf": round(swolf_weighted / swolf_lengths, 1) if swolf_lengths else None,
            "by_stroke": by_stroke,
            "excluded_glitch_laps": sorted(set(glitches)),
        },
        "by_workout_step": sorted(by_step.values(), key=lambda x: x["workout_step_index"]),
        "laps": laps_out,
    }


def continuous_efforts(splits: dict, stroke: str = "FREESTYLE") -> list[dict]:
    """Continuous single-stroke swims (one lap each), for the CSS estimate."""
    efforts = []
    for lap in (splits or {}).get("lapDTOs") or []:
        lengths = [_length(x) for x in lap.get("lengthDTOs") or []]
        active = [x for x in lengths if x["active"]]
        if not active or any(not x["plausible"] or x["stroke"] != stroke for x in active):
            continue
        distance = sum(x["distance_m"] for x in active)
        seconds = sum(x["duration_s"] for x in active)
        if distance > 0 and seconds > 0:
            efforts.append({"distance_m": distance, "duration_s": seconds, "lap_number": lap.get("lapIndex")})
    return efforts


def estimate_css(activities: list[dict]) -> dict:
    """Critical swim speed from the best training effort at each distance.

    activities: [{"activity_id", "date", "splits"}]. Takes the fastest
    continuous freestyle effort per distance (at least MIN_CSS_EFFORT_M) and
    fits distance = CS * time + D' by least squares. CS is the slope; CSS
    pace is 100 / CS. The classic 400/200 test is this fit with two points.
    """
    best = {}
    for activity in activities:
        for effort in continuous_efforts(activity.get("splits")):
            if effort["distance_m"] < MIN_CSS_EFFORT_M:
                continue
            key = effort["distance_m"]
            if key not in best or effort["duration_s"] < best[key]["duration_s"]:
                best[key] = {**effort, "activity_id": activity.get("activity_id"), "date": activity.get("date")}
    points = sorted(best.values(), key=lambda x: x["distance_m"])
    caveats = [
        "Estimated from training laps, not a CSS test: efforts were not all-out, "
        "so the result is usually slower than a tested CSS.",
        "Only continuous freestyle laps count; drills, mixed strokes and glitch lengths are left out.",
        "A longer best effort (300-400 m or more) makes the fit much more reliable.",
    ]
    result = {"method": "critical speed fit: distance = CS * time + D' over best effort per distance",
              "efforts_used": points, "activities_considered": len(activities), "caveats": caveats}
    for p in points:
        p["pace_s_per_100m"] = pace_per_100m(p["distance_m"], p["duration_s"])
        p["pace"] = format_pace(p["pace_s_per_100m"])
    longest = max((p["distance_m"] for p in points), default=0)
    if len(points) < 2 or longest < MIN_LONGEST_EFFORT_M:
        result.update(status="insufficient_data", message=(
            f"Need best continuous freestyle efforts at two or more distances of at least "
            f"{MIN_CSS_EFFORT_M} m, the longest at least {MIN_LONGEST_EFFORT_M} m; found {len(points)} "
            f"distance(s), longest {longest:.0f} m. Swim a continuous 400 m and 200 m (a CSS test: "
            "CSS = (T400 - T200) / 2 per 100 m) or longer unbroken sets."))
        return result
    n = len(points)
    ts = [p["duration_s"] for p in points]
    ds = [p["distance_m"] for p in points]
    mt, md = sum(ts) / n, sum(ds) / n
    sxx = sum((t - mt) ** 2 for t in ts)
    sxy = sum((t - mt) * (d - md) for t, d in zip(ts, ds))
    if sxx == 0 or sxy <= 0:
        result.update(status="inconsistent_data",
                      message="Longer efforts were not slower per metre than shorter ones; the fit is meaningless.")
        return result
    cs = sxy / sxx
    d_prime = md - cs * mt
    ss_tot = sum((d - md) ** 2 for d in ds)
    ss_res = sum((d - (cs * t + d_prime)) ** 2 for t, d in zip(ts, ds))
    css_pace = 100.0 / cs
    result.update(
        status="estimated",
        css_speed_mps=round(cs, 4),
        css_seconds_per_100m=round(css_pace, 1),
        css_pace=format_pace(css_pace),
        d_prime_m=round(d_prime, 1),
        r_squared=round(1 - ss_res / ss_tot, 4) if ss_tot else None,
        points=n,
        longest_effort_m=max(ds),
    )
    if n == 2:
        result["caveats"].append("Only two distances: the fit passes through both exactly, so r_squared says nothing.")
    if d_prime < 0:
        result["caveats"].append("D' is negative: the short efforts were relatively slow, so CS is overestimated.")
    return result
