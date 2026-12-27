import json
from unittest.mock import Mock
import pytest
from mcp.server.fastmcp import FastMCP
from garmin_mcp import workouts, workout_builders
from garmin_mcp.swimming import pool_template


async def invoke(app, name, args):
    result = await app.call_tool(name, args)
    return json.loads(result[0][0].text)


@pytest.mark.asyncio
async def test_create_and_lint():
    client = Mock()
    client.upload_workout.return_value = {"workoutId": 42, "workoutName": "Swim"}
    client.get_workout_by_id.return_value = pool_template()
    workouts.configure(client)
    workout_builders.configure(client)
    app = FastMCP("swimming")
    workouts.register_tools(app)
    workout_builders.register_tools(app)
    result = await invoke(app, "create_swim_workout", {"name": "Swim", "steps": pool_template()["workoutSegments"][0]["workoutSteps"], "css_seconds_per_100m": 120})
    assert result["workout_id"] == 42
    assert client.upload_workout.call_args.args[0]["poolLength"] == 25
    result = await invoke(app, "validate_workout_structure", {"workout_id": 42, "expected_distance_m": 1000})
    assert result["valid"]
    assert result["totals"]["total_distance_m"] == 1000
    client.get_workout_by_id.side_effect = RuntimeError("API unavailable")
    result = await invoke(app, "validate_workout_structure", {"workout_id": 42})
    assert not result["valid"]
    assert "API unavailable" in result["error"]


@pytest.mark.asyncio
async def test_calendar_empty_page_still_continues():
    client = Mock()
    client.query_garmin_graphql.return_value = {"data": {"workoutScheduleSummariesScalar": []}}
    workouts.configure(client)
    app = FastMCP("pages")
    workouts.register_tools(app)
    result = await invoke(app, "get_scheduled_workouts", {"start_date": "2026-01-01", "end_date": "2026-03-01"})
    assert result["count"] == 0
    assert result["next_start_date"] == "2026-02-01"
    assert 'endDate:"2026-01-31"' in client.query_garmin_graphql.call_args.args[0]["query"]


@pytest.mark.asyncio
async def test_create_swim_workout_description_targets_and_warnings():
    client = Mock()
    client.upload_workout.return_value = {"workoutId": 7, "workoutName": "W"}
    workout_builders.configure(client)
    app = FastMCP("swim-new")
    workout_builders.register_tools(app)
    steps = [
        {"type": "ExecutableStepDTO", "stepType": {"stepTypeId": 3, "stepTypeKey": "interval"},
         "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance"}, "endConditionValue": 100,
         "stroke": "free", "css_percent": 80},
        {"type": "ExecutableStepDTO", "stepType": {"stepTypeId": 3, "stepTypeKey": "interval"},
         "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance"}, "endConditionValue": 50,
         "strokeType": {"strokeTypeId": 7}},
    ]
    result = await invoke(app, "create_swim_workout", {"name": "W", "steps": steps, "css_seconds_per_100m": 100,
                                                       "description": "notes"})
    assert result["status"] == "success"
    assert any("strokeTypeId 7" in w for w in result["warnings"])
    payload = client.upload_workout.call_args.args[0]
    assert payload["description"] == "notes"
    first = payload["workoutSegments"][0]["workoutSteps"][0]
    assert first["targetValueOne"] == pytest.approx(0.8)
    assert first["strokeType"]["strokeTypeKey"] == "free"


@pytest.mark.asyncio
async def test_validate_allows_trailing_rest_and_checks_strokes():
    workout = pool_template()
    workout["workoutSegments"][0]["workoutSteps"][0]["strokeType"] = {"strokeTypeId": 6, "strokeTypeKey": "fly"}
    client = Mock()
    client.get_workout_by_id.return_value = workout
    workouts.configure(client)
    app = FastMCP("lint")
    workouts.register_tools(app)
    result = await invoke(app, "validate_workout_structure", {"workout_id": 1, "allow_trailing_rest": True})
    assert not result["valid"]
    assert "STROKETYPE_MISMATCH" in {i["code"] for i in result["issues"]}


@pytest.mark.asyncio
async def test_get_workout_types():
    client = Mock()
    client.get_workout_types.return_value = {"workoutStrokeTypes": [{"strokeTypeId": 4, "strokeTypeKey": "drill"}]}
    workouts.configure(client)
    app = FastMCP("types")
    workouts.register_tools(app)
    result = await invoke(app, "get_workout_types", {})
    assert result["workoutStrokeTypes"][0]["strokeTypeKey"] == "drill"
    client.get_workout_types.side_effect = RuntimeError("boom")
    raw = await app.call_tool("get_workout_types", {})
    assert "Error retrieving workout types: boom" in raw[0][0].text
