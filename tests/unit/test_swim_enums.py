import pytest
from garmin_mcp import swim_enums
from garmin_mcp.swim_enums import EQUIPMENT_TYPES, STROKE_TYPES, check_enum_block, equipment_block, stroke_block
from garmin_mcp.workouts import _normalize_workout_steps
from garmin_mcp.workout_analysis import analyze_workout
from garmin_mcp.workout_templates import WORKOUT_STRUCTURE_REFERENCE


def wrap(step):
    return {"workoutSegments": [{"workoutSteps": [step]}]}


@pytest.mark.parametrize("ident,key", list(STROKE_TYPES.items()))
def test_every_stroke_round_trips(ident, key):
    step = {"strokeType": {"strokeTypeId": ident, "strokeTypeKey": key}}
    warnings = []
    _normalize_workout_steps(wrap(step), warnings)
    assert warnings == []
    assert stroke_block(ident) == {"strokeTypeId": ident, "strokeTypeKey": key, "displayOrder": ident}


@pytest.mark.parametrize("ident,key", list(EQUIPMENT_TYPES.items()))
def test_every_equipment_round_trips(ident, key):
    step = {"equipmentType": {"equipmentTypeId": ident, "equipmentTypeKey": key}}
    warnings = []
    _normalize_workout_steps(wrap(step), warnings)
    assert warnings == []
    assert equipment_block(ident)["equipmentTypeKey"] == key


def test_account_verified_ids():
    assert STROKE_TYPES[1] == "any_stroke"
    assert STROKE_TYPES[4] == "drill"


def test_missing_or_null_key_is_filled():
    # The deployed validator raised "1 requires 'fins', got None" here.
    for block in ({"equipmentTypeId": 1}, {"equipmentTypeId": 1, "equipmentTypeKey": None}):
        step = {"equipmentType": dict(block)}
        _normalize_workout_steps(wrap(step))
        assert step["equipmentType"] == {"equipmentTypeId": 1, "equipmentTypeKey": "fins", "displayOrder": 1}


def test_key_only_fills_id():
    step = {"strokeType": {"strokeTypeKey": "drill"}}
    _normalize_workout_steps(wrap(step))
    assert step["strokeType"]["strokeTypeId"] == 4


@pytest.mark.parametrize("field,block", [
    ("strokeType", {"strokeTypeId": 4, "strokeTypeKey": "free"}),
    ("strokeType", {"strokeTypeId": 9, "strokeTypeKey": "drill"}),
    ("equipmentType", {"equipmentTypeId": 1, "equipmentTypeKey": "pull_buoy"}),
])
def test_inconsistent_pair_rejected(field, block):
    with pytest.raises(ValueError, match="MISMATCH|is"):
        _normalize_workout_steps(wrap({field: block}))


def test_unknown_id_warns_and_passes():
    step = {"strokeType": {"strokeTypeId": 7, "strokeTypeKey": "individual_medley"}}
    warnings = []
    _normalize_workout_steps(wrap(step), warnings)
    assert len(warnings) == 1 and "strokeTypeId 7" in warnings[0]
    assert step["strokeType"]["strokeTypeKey"] == "individual_medley"


def test_lint_reports_same_findings_without_repairing():
    block = {"strokeTypeId": 6, "strokeTypeKey": "back"}
    issues = check_enum_block("strokeType", block, "s", repair=False)
    assert issues[0]["severity"] == "error"
    workout = {"workoutSegments": [{"workoutSteps": [
        {"stepOrder": 1, "endCondition": {"conditionTypeKey": "distance"}, "endConditionValue": 50,
         "strokeType": {"strokeTypeId": 8}}]}]}
    result = analyze_workout(workout)
    assert result["valid"]
    assert any(i["code"] == "UNKNOWN_STROKETYPE" for i in result["issues"])


def test_aliases():
    assert stroke_block("Freestyle")["strokeTypeId"] == 6
    assert equipment_block("buoy")["equipmentTypeKey"] == "pull_buoy"
    with pytest.raises(ValueError):
        stroke_block("doggy")


def test_reference_uses_the_shared_map():
    fields = WORKOUT_STRUCTURE_REFERENCE["swimming_fields"]
    assert fields["strokeType"] == {str(k): v for k, v in STROKE_TYPES.items()}
    assert fields["equipmentType"] == {str(k): v for k, v in EQUIPMENT_TYPES.items()}
    assert "filled in" in fields["equipment_shape"]
