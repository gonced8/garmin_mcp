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
         "strokeType": {"strokeTypeId": 42}},
    ]
    result = await invoke(app, "create_swim_workout", {"name": "W", "steps": steps, "css_seconds_per_100m": 100,
                                                       "description": "notes"})
    assert result["status"] == "success"
    assert any("strokeTypeId 42" in w for w in result["warnings"])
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
    client.get_workout_types.return_value = {"workoutStrokeTypes": [
        {"strokeTypeId": 4, "strokeTypeKey": "drill"}, {"strokeTypeId": 11, "strokeTypeKey": "new_stroke"}]}
    workouts.configure(client)
    app = FastMCP("types")
    workouts.register_tools(app)
    result = await invoke(app, "get_workout_types", {})
    assert result["types"]["workoutStrokeTypes"][0]["strokeTypeKey"] == "drill"
    diff = result["differences_from_bundled_map"]["workoutStrokeTypes"]
    assert diff["added"] == {"11": "new_stroke"}
    assert "6" in diff["removed"]  # the stub list leaves out the other strokes
    client.get_workout_types.side_effect = RuntimeError("boom")
    raw = await app.call_tool("get_workout_types", {})
    assert "Error retrieving workout types: boom" in raw[0][0].text


@pytest.mark.asyncio
async def test_scheduled_listing_retries_until_new_entry_appears(monkeypatch):
    # Live: a listing right after scheduling omitted the new entry.
    sleeps = []
    async def fake_sleep(seconds):
        sleeps.append(seconds)
    monkeypatch.setattr(workouts.asyncio, "sleep", fake_sleep)
    entry = {"scheduleDate": "2026-12-28", "scheduledWorkoutId": 99, "workoutId": 5, "workoutName": "Swim"}
    client = Mock()
    client.query_garmin_graphql.side_effect = [
        {"data": {"workoutScheduleSummariesScalar": []}},
        {"data": {"workoutScheduleSummariesScalar": [entry]}},
    ]
    workouts.configure(client)
    app = FastMCP("lag")
    workouts.register_tools(app)
    result = await invoke(app, "get_scheduled_workouts", {
        "start_date": "2026-12-28", "end_date": "2026-12-28", "expect_scheduled_workout_ids": [99]})
    assert result["count"] == 1
    assert result["attempts"] == 2
    assert result["missing_scheduled_workout_ids"] == []
    assert sleeps == [2]


@pytest.mark.asyncio
async def test_scheduled_listing_reports_still_missing(monkeypatch):
    async def fake_sleep(seconds):
        return None
    monkeypatch.setattr(workouts.asyncio, "sleep", fake_sleep)
    client = Mock()
    client.query_garmin_graphql.return_value = {"data": {"workoutScheduleSummariesScalar": []}}
    workouts.configure(client)
    app = FastMCP("lag2")
    workouts.register_tools(app)
    result = await invoke(app, "get_scheduled_workouts", {
        "start_date": "2026-12-28", "end_date": "2026-12-28", "expect_scheduled_workout_ids": [99]})
    assert result["missing_scheduled_workout_ids"] == [99]
    assert result["attempts"] == 3
    assert client.query_garmin_graphql.call_count == 3


@pytest.mark.asyncio
async def test_scheduled_listing_no_retry_without_expectation():
    client = Mock()
    client.query_garmin_graphql.return_value = {"data": {"workoutScheduleSummariesScalar": []}}
    workouts.configure(client)
    app = FastMCP("lag3")
    workouts.register_tools(app)
    raw = await app.call_tool("get_scheduled_workouts", {"start_date": "2026-12-28", "end_date": "2026-12-28"})
    assert "No workouts scheduled" in raw[0][0].text
    assert client.query_garmin_graphql.call_count == 1


def test_pool_workout_stored_by_garmin_has_no_spurious_warnings():
    # Live 1806624577: segment poolLength null, workout poolLength 25.
    from garmin_mcp.workout_analysis import analyze_workout
    workout = pool_template()
    workout["workoutSegments"][0]["poolLength"] = None
    codes = {i["code"] for i in analyze_workout(workout)["issues"]}
    assert "SEGMENT_POOL_LENGTH" not in codes


@pytest.mark.asyncio
async def test_create_swim_workout_recovers_after_dropped_connection(monkeypatch):
    import requests
    import garmin_mcp.safe_upload as safe_upload
    monkeypatch.setattr(safe_upload, "CHECK_DELAYS_S", (0, 0))
    client = Mock()
    client.upload_workout.side_effect = [requests.exceptions.ConnectionError("Remote end closed connection"),
                                         {"workoutId": 43, "workoutName": "Swim"}]
    client.get_workouts.return_value = []
    workout_builders.configure(client)
    app = FastMCP("swimming")
    workout_builders.register_tools(app)
    result = await invoke(app, "create_swim_workout", {"name": "Swim", "steps": pool_template()["workoutSegments"][0]["workoutSteps"]})
    assert result["workout_id"] == 43 and result["upload_recovery"]["action"] == "retried"
    assert client.upload_workout.call_count == 2
