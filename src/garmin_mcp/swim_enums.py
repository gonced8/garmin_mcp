"""Single source of truth for Garmin swim stroke and equipment IDs.

Used by the pool builder (swimming.py), the upload validator (workouts.py),
the structure lint (workout_analysis.py) and the workout://reference/structure
resource, so the four can never disagree again.

Every ID below was read back from a stored workout on a real account
(get_workout_by_id raw=true): 1 any_stroke ("Braçada" in the app), 4 drill
("Exercício"), the four named strokes, and equipment 0-5. IDs not listed here
are passed through with a warning, never rejected: Garmin may define more
(for example an individual-medley stroke), and get_workout_types lists them.
Do not add an ID here without reading it back from Garmin.
"""

STROKE_TYPES = {
    0: None,           # no stroke set; the watch lets the swimmer choose
    1: "any_stroke",
    2: "backstroke",
    3: "breaststroke",
    4: "drill",
    5: "fly",
    6: "free",
}

EQUIPMENT_TYPES = {
    0: None,           # no equipment
    1: "fins",
    2: "kickboard",
    3: "paddles",
    4: "pull_buoy",
    5: "snorkel",
}

# Friendly names accepted by the builder's "stroke" / "equipment" shorthands.
STROKE_ALIASES = {
    "none": 0, "choice": 0,
    "any": 1, "any_stroke": 1,
    "back": 2, "backstroke": 2,
    "breast": 3, "breaststroke": 3,
    "drill": 4,
    "fly": 5, "butterfly": 5,
    "free": 6, "freestyle": 6, "crawl": 6,
}

EQUIPMENT_ALIASES = {
    "none": 0,
    "fins": 1,
    "kickboard": 2, "board": 2,
    "paddles": 3,
    "pull_buoy": 4, "buoy": 4,
    "snorkel": 5,
}

ENUM_FIELDS = {
    "strokeType": ("strokeTypeId", "strokeTypeKey", STROKE_TYPES),
    "equipmentType": ("equipmentTypeId", "equipmentTypeKey", EQUIPMENT_TYPES),
}


def _resolve(value, aliases, mapping, label):
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a name or an integer ID, got {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip().lower().replace("-", "_").replace(" ", "_")
        if text.isdigit():
            return int(text)
        if text in aliases:
            return aliases[text]
        names = sorted(k for k in aliases if k not in ("none",))
        raise ValueError(f"Unknown {label} {value!r}; use one of {names} or an integer ID")
    raise ValueError(f"{label} must be a name or an integer ID, got {value!r}")


def stroke_block(value) -> dict:
    """Full strokeType block from an ID or a friendly name."""
    ident = _resolve(value, STROKE_ALIASES, STROKE_TYPES, "stroke")
    return {"strokeTypeId": ident, "strokeTypeKey": STROKE_TYPES.get(ident), "displayOrder": ident}


def equipment_block(value) -> dict:
    """Full equipmentType block from an ID or a friendly name."""
    ident = _resolve(value, EQUIPMENT_ALIASES, EQUIPMENT_TYPES, "equipment")
    return {"equipmentTypeId": ident, "equipmentTypeKey": EQUIPMENT_TYPES.get(ident), "displayOrder": ident}


def check_enum_block(field: str, block: dict, path: str, repair: bool = True) -> list[dict]:
    """Check one strokeType/equipmentType block against the shared map.

    Returns lint-style issues ({code, path, message, severity}). A key that
    contradicts a known ID is an error. An ID outside the map is a warning.
    With repair=True a missing or null key (or ID) is filled in from the map,
    so {"equipmentTypeId": 1} uploads as fins instead of failing.
    """
    id_field, key_field, mapping = ENUM_FIELDS[field]
    reverse = {v: k for k, v in mapping.items() if v is not None}
    where = f"{path}.{field}"
    issues = []

    def issue(code, message, severity):
        issues.append({"code": code, "path": where, "message": message, "severity": severity})

    ident, key = block.get(id_field), block.get(key_field)
    if isinstance(ident, str) and ident.strip().isdigit():
        ident = int(ident)
        if repair:
            block[id_field] = ident
    if ident is not None and (isinstance(ident, bool) or not isinstance(ident, int)):
        issue(f"INVALID_{field.upper()}", f"{id_field} must be an integer, got {ident!r}", "error")
        return issues

    if ident is None:
        if key is None:
            return issues
        if key in reverse:
            if repair:
                block[id_field] = reverse[key]
                block.setdefault("displayOrder", reverse[key])
            return issues
        issue(f"UNKNOWN_{field.upper()}", f"{key_field} {key!r} is not in the verified map and has no {id_field}", "warning")
        return issues

    if ident in mapping:
        expected = mapping[ident]
        if key is not None and key != expected:
            issue(f"{field.upper()}_MISMATCH",
                  f"{id_field} {ident} is {expected!r} but {key_field} is {key!r}", "error")
        elif repair:
            block[key_field] = expected
            block.setdefault("displayOrder", ident)
        return issues

    if key is not None and key in reverse:
        issue(f"{field.upper()}_MISMATCH",
              f"{key_field} {key!r} is {id_field} {reverse[key]}, not {ident}", "error")
        return issues
    issue(f"UNKNOWN_{field.upper()}",
          f"{id_field} {ident} is not in the verified map {sorted(mapping)}; Garmin may store it "
          "differently than intended. Check it with get_workout_by_id(raw=true) after upload.",
          "warning")
    return issues


def reference() -> dict:
    """The swim enum section of workout://reference/structure."""
    return {
        "strokeType": {str(k): v for k, v in STROKE_TYPES.items()},
        "stroke_shape": ("{strokeTypeId, strokeTypeKey, displayOrder}; displayOrder equals the ID. "
                         "0 (or omitted) leaves the stroke to the swimmer; 1 any_stroke shows as a generic stroke."),
        "equipmentType": {str(k): v for k, v in EQUIPMENT_TYPES.items()},
        "equipment_shape": ("{equipmentTypeId, equipmentTypeKey, displayOrder}. A known ID needs its exact key or no key: "
                            "a missing or null key is filled in, a different key is rejected. Omitted means none (0)."),
        "unknown_ids": ("IDs outside these maps are uploaded with a warning, not rejected. "
                        "get_workout_types lists every ID Garmin defines."),
        "aliases": {"stroke": sorted(STROKE_ALIASES), "equipment": sorted(EQUIPMENT_ALIASES)},
    }
