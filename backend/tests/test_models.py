import pytest
from models import ProjectModel, ProjectType, ProjectStatus, MascotMood, make_envelope
from providers.mock_providers import SAMPLE_PROJECTS

def test_project_model_valid():
    p = ProjectModel(
        id="test-1",
        name="Short Name",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=45.5,
        monthly_budget=100.0,
        streak=5,
        deploy_history=[True, True, True, True, True],
        has_uncommitted=False
    )
    d = p.to_dict()
    assert d["id"] == "test-1"
    assert d["name"] == "Short Name"
    assert d["type"] == "GITHUB_AWS"
    assert d["status"] == "GREEN"
    assert d["mascot_mood"] == "HAPPY"
    assert d["monthly_cost"] == 45.50
    assert d["streak"] == 5
    assert len(d["deploy_history"]) == 5
    # Confirm no latency or status_reason fields exist
    assert "latency" not in d
    assert "status_reason" not in d

def test_project_model_name_too_long():
    with pytest.raises(ValueError, match="exceeds maximum length of 14"):
        ProjectModel(
            id="test-long",
            name="This Name Is Too Long",  # 21 chars > 14
            type=ProjectType.VIEW_ONLY,
            status=ProjectStatus.NO_CI,
            mascot_mood=MascotMood.SLEEPING,
            monthly_cost=0.0,
            monthly_budget=0.0,
            streak=0,
            deploy_history=[True, True, True, True, True],
            has_uncommitted=False
        )

def test_project_model_deploy_history_length():
    with pytest.raises(ValueError, match="must contain exactly 5 booleans"):
        ProjectModel(
            id="test-hist",
            name="Valid Name",
            type=ProjectType.GITHUB_ONLY,
            status=ProjectStatus.RED,
            mascot_mood=MascotMood.PANIC,
            monthly_cost=0.0,
            monthly_budget=0.0,
            streak=0,
            deploy_history=[True, False],  # Not 5
            has_uncommitted=False
        )

def test_sample_projects_coverage():
    assert len(SAMPLE_PROJECTS) >= 4

    types = {p.type for p in SAMPLE_PROJECTS}
    statuses = {p.status for p in SAMPLE_PROJECTS}
    moods = {p.mascot_mood for p in SAMPLE_PROJECTS}

    # Verify every required type is covered
    assert ProjectType.VIEW_ONLY in types
    assert ProjectType.GITHUB_ONLY in types
    assert ProjectType.GITHUB_AWS in types

    # Verify every status is covered
    assert ProjectStatus.GREEN in statuses
    assert ProjectStatus.AMBER in statuses
    assert ProjectStatus.RED in statuses
    assert ProjectStatus.NO_CI in statuses

    # Verify every mascot mood is covered
    assert MascotMood.HAPPY in moods
    assert MascotMood.CAUTIOUS in moods
    assert MascotMood.PANIC in moods
    assert MascotMood.SLEEPING in moods

    # Verify no project name exceeds 14 chars
    for p in SAMPLE_PROJECTS:
        assert len(p.name) <= 14
        d = p.to_dict()
        assert "latency" not in d
        assert "status_reason" not in d

def test_make_envelope():
    env = make_envelope("TEST_TYPE", {"key": "val"})
    assert env["protocol_version"] == "1.0"
    assert env["type"] == "TEST_TYPE"
    assert env["payload"] == {"key": "val"}
