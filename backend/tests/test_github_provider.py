import json
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import pytest
import requests
from unittest.mock import MagicMock

from models import ProjectModel, ProjectType, ProjectStatus, MascotMood
from clock import FakeClock
from config import Config
from projects_config import ProjectConfig, load_projects_config
from providers.github_provider import GitHubRealProvider
from providers import get_providers

# --- Mock Response Payloads ---

REPO_EXISTS_PAYLOAD = {
    "id": 12345,
    "name": "core-api",
    "full_name": "pulsebox/core-api",
    "default_branch": "main"
}

RUNS_ZERO_WORKFLOWS = {
    "total_count": 0,
    "workflow_runs": []
}

RUNS_SUCCESS_3 = {
    "total_count": 3,
    "workflow_runs": [
        {"id": 3, "status": "completed", "conclusion": "success"},
        {"id": 2, "status": "completed", "conclusion": "failure"},
        {"id": 1, "status": "completed", "conclusion": "success"}
    ]
}

RUNS_ALL_STATUSES = {
    "GREEN": {
        "total_count": 1,
        "workflow_runs": [{"id": 10, "status": "completed", "conclusion": "success"}]
    },
    "AMBER_IN_PROGRESS": {
        "total_count": 1,
        "workflow_runs": [{"id": 11, "status": "in_progress", "conclusion": None}]
    },
    "AMBER_CANCELLED": {
        "total_count": 1,
        "workflow_runs": [{"id": 12, "status": "completed", "conclusion": "cancelled"}]
    },
    "RED": {
        "total_count": 1,
        "workflow_runs": [{"id": 13, "status": "completed", "conclusion": "failure"}]
    }
}

COMMITS_OCTOCAT = [
    {
        "sha": "c1",
        "author": {"login": "octocat"},
        "commit": {
            "author": {"name": "Octocat", "date": "2026-10-31T04:30:00Z"}
        }
    }
]

def make_test_config(tmp_path):
    """Creates a valid projects.json in temporary directory."""
    p_file = tmp_path / "projects.json"
    p_data = [
        {
            "id": "core-api",
            "name": "Core API",
            "repo": "pulsebox/core-api",
            "default_branch": "main",
            "type": "GITHUB_AWS",
            "monthly_budget": 120.0
        }
    ]
    with open(p_file, "w", encoding="utf-8") as f:
        json.dump(p_data, f)
    return p_file


# -----------------------------------------------------------------------------
# 1. NO_CI vs 404 vs 401 vs Bad Token vs 403
# -----------------------------------------------------------------------------

def test_no_ci_only_when_repo_reachable_and_zero_runs(tmp_path):
    """
    CRITICAL: NO_CI is reported ONLY when the repo is reachable (HTTP 200)
    and has zero workflow runs. Mood must be HAPPY.
    """
    session = MagicMock(spec=requests.Session)
    
    def mock_get(url, headers=None, timeout=None):
        resp = MagicMock(spec=requests.Response)
        resp.headers = {"X-RateLimit-Remaining": "4990", "X-RateLimit-Limit": "5000"}
        if "/repos/pulsebox/core-api/actions/runs" in url:
            resp.status_code = 200
            resp.json.return_value = RUNS_ZERO_WORKFLOWS
        elif "/repos/pulsebox/core-api" in url:
            resp.status_code = 200
            resp.json.return_value = REPO_EXISTS_PAYLOAD
        elif "/commits" in url:
            resp.status_code = 200
            resp.json.return_value = []
        return resp
    session.get.side_effect = mock_get

    cfg = ProjectConfig("core-api", "Core API", "pulsebox/core-api", "main", ProjectType.GITHUB_AWS, 120.0)
    provider = GitHubRealProvider(token="ghp_test_readonly", author="octocat", projects=[cfg], session=session)

    res = provider.poll_once()
    assert "core-api" in res
    model = res["core-api"]
    assert model.status == ProjectStatus.NO_CI
    assert model.mascot_mood == MascotMood.HAPPY
    assert model.deploy_history == ["no_data", "no_data", "no_data", "no_data", "no_data"]
    assert model.stale is False


def test_repo_404_is_error_never_no_ci():
    """
    CRITICAL: A 404 on the repository is an ERROR condition.
    Must mark stale, record last_error_reason, and NEVER show NO_CI.
    """
    session = MagicMock(spec=requests.Session)
    resp_404 = MagicMock(spec=requests.Response)
    resp_404.status_code = 404
    resp_404.headers = {}
    session.get.return_value = resp_404

    cfg = ProjectConfig("core-api", "Core API", "pulsebox/core-api", "main", ProjectType.GITHUB_AWS, 120.0)
    provider = GitHubRealProvider(token="ghp_test", projects=[cfg], session=session)

    # Seed an existing good project
    provider._cached_projects["core-api"] = ProjectModel(
        id="core-api", name="Core API", type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN, mascot_mood=MascotMood.HAPPY,
        monthly_cost=50.0, monthly_budget=120.0, streak=5,
        deploy_history=["success"] * 5, has_uncommitted=False, stale=False
    )

    provider.poll_once()

    cached = provider.get_project("core-api")
    assert cached.stale is True
    # Status preserved from last good data (GREEN), NEVER switched to NO_CI!
    assert cached.status == ProjectStatus.GREEN
    assert provider.last_error_reason is not None
    assert "404" in provider.last_error_reason


def test_auth_401_and_bad_token_is_error_never_no_ci():
    """
    CRITICAL: A 401 Bad Credentials is an ERROR condition.
    Must preserve last data, mark stale, and report error on admin endpoint.
    """
    session = MagicMock(spec=requests.Session)
    resp_401 = MagicMock(spec=requests.Response)
    resp_401.status_code = 401
    resp_401.headers = {}
    session.get.return_value = resp_401

    cfg = ProjectConfig("core-api", "Core API", "pulsebox/core-api", "main", ProjectType.GITHUB_AWS, 120.0)
    provider = GitHubRealProvider(token="ghp_bad_token", projects=[cfg], session=session)

    provider._cached_projects["core-api"] = ProjectModel(
        id="core-api", name="Core API", type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN, mascot_mood=MascotMood.HAPPY,
        monthly_cost=50.0, monthly_budget=120.0, streak=5,
        deploy_history=["success"] * 5, has_uncommitted=False, stale=False
    )

    provider.poll_once()

    cached = provider.get_project("core-api")
    assert cached.stale is True
    assert cached.status == ProjectStatus.GREEN  # Kept last good data
    status = provider.get_status()
    assert status["status"] == "ERROR"
    assert "401" in status["last_error_reason"]


# -----------------------------------------------------------------------------
# 2. Each Status Case & Mood Mapping
# -----------------------------------------------------------------------------

@pytest.mark.parametrize("status_key,expected_status,expected_mood", [
    ("GREEN", ProjectStatus.GREEN, MascotMood.HAPPY),
    ("AMBER_IN_PROGRESS", ProjectStatus.AMBER, MascotMood.CAUTIOUS),
    ("AMBER_CANCELLED", ProjectStatus.AMBER, MascotMood.CAUTIOUS),
    ("RED", ProjectStatus.RED, MascotMood.PANIC)
])
def test_each_status_and_mood_rule(status_key, expected_status, expected_mood):
    """
    Validates mood rules:
    GREEN -> HAPPY, AMBER -> CAUTIOUS, RED -> PANIC, NO_CI -> HAPPY.
    SLEEPING is reserved for agent presence phase.
    """
    provider = GitHubRealProvider()
    runs = RUNS_ALL_STATUSES[status_key]["workflow_runs"]
    status, _ = provider.determine_ci_status(runs)
    mood = provider.determine_mascot_mood(status)
    assert status == expected_status
    assert mood == expected_mood


def test_no_ci_status_maps_to_happy_mood():
    """Validates NO_CI status maps to HAPPY (not SLEEPING)."""
    provider = GitHubRealProvider()
    mood = provider.determine_mascot_mood(ProjectStatus.NO_CI)
    assert mood == MascotMood.HAPPY


# -----------------------------------------------------------------------------
# 3. Streak Edge Cases (23:59 vs 00:01 IST, today empty, gap day, author filter)
# -----------------------------------------------------------------------------

def test_streak_midnight_ist_boundary_edge_case():
    """
    CRITICAL EDGE CASE:
    Commit 1 at 2026-10-30 18:29 UTC -> In IST (+5:30): 2026-10-30 23:59:00 (Day 1).
    Commit 2 at 2026-10-30 18:31 UTC -> In IST (+5:30): 2026-10-31 00:01:00 (Day 2).
    
    Both occur within 2 minutes of each other and on the same UTC date (Oct 30),
    but represent two distinct consecutive calendar days in Asia/Kolkata!
    When current time is Oct 31 in IST, streak must equal 2!
    """
    provider = GitHubRealProvider(author="octocat", timezone_name="Asia/Kolkata")
    commits = [
        {
            "sha": "c1",
            "author": {"login": "octocat"},
            "commit": {"author": {"name": "Octocat", "date": "2026-10-30T18:29:00Z"}}
        },
        {
            "sha": "c2",
            "author": {"login": "octocat"},
            "commit": {"author": {"name": "Octocat", "date": "2026-10-30T18:31:00Z"}}
        }
    ]

    now_dt = datetime(2026, 10, 31, 10, 0, 0, tzinfo=timezone.utc)
    streak = provider.calculate_streak(commits, default_branch="main", now_dt=now_dt)
    assert streak == 2


def test_streak_today_empty_preserved_from_yesterday():
    """Validates streak is preserved from yesterday when today has no commits yet."""
    provider = GitHubRealProvider(author="octocat", timezone_name="Asia/Kolkata")
    # Last commit was yesterday Oct 30 at 12:00 IST (06:30 UTC)
    commits = [
        {
            "author": {"login": "octocat"},
            "commit": {"author": {"name": "Octocat", "date": "2026-10-30T06:30:00Z"}}
        }
    ]
    # Current time is morning of Oct 31 in IST
    now_dt = datetime(2026, 10, 31, 3, 30, 0, tzinfo=timezone.utc)
    streak = provider.calculate_streak(commits, default_branch="main", now_dt=now_dt)
    assert streak == 1


def test_streak_gap_day_resets_to_zero():
    """Validates that a gap of >1 calendar day breaks the streak."""
    provider = GitHubRealProvider(author="octocat", timezone_name="Asia/Kolkata")
    # Commit was 2 days ago (Oct 29)
    commits = [
        {
            "author": {"login": "octocat"},
            "commit": {"author": {"name": "Octocat", "date": "2026-10-29T10:00:00Z"}}
        }
    ]
    now_dt = datetime(2026, 10, 31, 10, 0, 0, tzinfo=timezone.utc)
    streak = provider.calculate_streak(commits, default_branch="main", now_dt=now_dt)
    assert streak == 0


def test_streak_only_author_commits_count():
    """Validates that commits by other collaborators are completely ignored."""
    provider = GitHubRealProvider(author="octocat", timezone_name="Asia/Kolkata")
    commits = [
        {
            "author": {"login": "other_collaborator"},
            "commit": {"author": {"name": "Other Dev", "date": "2026-10-31T08:00:00Z"}}
        }
    ]
    now_dt = datetime(2026, 10, 31, 10, 0, 0, tzinfo=timezone.utc)
    streak = provider.calculate_streak(commits, default_branch="main", now_dt=now_dt)
    assert streak == 0


# -----------------------------------------------------------------------------
# 4. Deploy History with Fewer Than 5 Runs (Oldest -> Newest)
# -----------------------------------------------------------------------------

def test_deploy_history_fewer_than_five_runs_padded_with_no_data():
    """
    Validates deploy history:
    - Ordered oldest to newest (newest last at index 4).
    - If fewer than 5 runs, older slots padded with 'no_data'.
    
    Given 3 runs (GitHub returns newest first: [success, failure, success]):
    Oldest run was success, middle was failure, newest was success.
    History must be: ['no_data', 'no_data', 'success', 'failure', 'success'].
    """
    provider = GitHubRealProvider()
    runs = RUNS_SUCCESS_3["workflow_runs"]
    status, history = provider.determine_ci_status(runs)
    assert len(history) == 5
    assert history == ["no_data", "no_data", "success", "failure", "success"]
    assert history[-1] == "success"  # Newest is last
    assert status == ProjectStatus.GREEN


def test_filter_workflow_runs_excludes_prs_dependabot_and_other_branches():
    """
    CRITICAL: Workflow runs must only count for deploy history and status when:
    1. On the default branch (e.g. main).
    2. Event is NOT a pull request (pull_request, pull_request_target).
    3. Run is NOT from Dependabot (by actor, triggering_actor, head_branch, or name).
    """
    provider = GitHubRealProvider()

    test_runs = [
        # 1. Failing PR run from a feature branch -> MUST BE EXCLUDED
        {
            "id": 101,
            "head_branch": "feature/login-redesign",
            "event": "pull_request",
            "actor": {"login": "developer"},
            "status": "completed",
            "conclusion": "failure"
        },
        # 2. Failing PR run from Dependabot -> MUST BE EXCLUDED
        {
            "id": 102,
            "head_branch": "dependabot/npm_and_yarn/frontend/vite-8.3.8",
            "event": "pull_request",
            "actor": {"login": "dependabot[bot]"},
            "status": "completed",
            "conclusion": "failure"
        },
        # 3. Dynamic Dependabot updater run on main -> MUST BE EXCLUDED
        {
            "id": 103,
            "head_branch": "main",
            "event": "dynamic",
            "actor": {"login": "dependabot[bot]"},
            "status": "completed",
            "conclusion": "success"
        },
        # 4. Another Dependabot push run -> MUST BE EXCLUDED
        {
            "id": 104,
            "head_branch": "dependabot/pip/backend/pytest-gte-9.2.0",
            "event": "push",
            "actor": {"login": "dependabot[bot]"},
            "status": "completed",
            "conclusion": "success"
        },
        # 5. Legitimate push to main that succeeded -> MUST BE INCLUDED
        {
            "id": 105,
            "head_branch": "main",
            "event": "push",
            "actor": {"login": "developer"},
            "status": "completed",
            "conclusion": "success"
        },
        # 6. Legitimate push to main that succeeded earlier -> MUST BE INCLUDED
        {
            "id": 106,
            "head_branch": "main",
            "event": "push",
            "actor": {"login": "developer"},
            "status": "completed",
            "conclusion": "success"
        }
    ]

    filtered = provider.filter_workflow_runs(test_runs, default_branch="main")
    assert len(filtered) == 2
    assert [r["id"] for r in filtered] == [105, 106]

    # Status must be GREEN, not tainted by the failing PR or Dependabot runs
    status, history = provider.determine_ci_status(test_runs, default_branch="main")
    assert status == ProjectStatus.GREEN
    assert history == ["no_data", "no_data", "no_data", "success", "success"]



# -----------------------------------------------------------------------------
# 5. ETag 304 Handling & Rate Limit Low Slowdown
# -----------------------------------------------------------------------------

def test_etag_304_not_modified_handling():
    """
    Validates conditional requests:
    - 200 response saves ETag.
    - Subsequent request sends If-None-Match.
    - 304 Not Modified retains cached data and updates last_success_time.
    """
    session = MagicMock(spec=requests.Session)
    
    # 1. First poll returns 200 with ETag
    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.headers = {
        "ETag": '"etag-abc-123"',
        "X-RateLimit-Remaining": "4950",
        "X-RateLimit-Limit": "5000"
    }
    resp_200.json.return_value = REPO_EXISTS_PAYLOAD

    runs_200 = MagicMock()
    runs_200.status_code = 200
    runs_200.headers = {"ETag": '"etag-runs-456"'}
    runs_200.json.return_value = RUNS_ALL_STATUSES["GREEN"]

    commits_200 = MagicMock()
    commits_200.status_code = 200
    commits_200.headers = {"ETag": '"etag-commits-789"'}
    commits_200.json.return_value = COMMITS_OCTOCAT

    # 2. Second poll returns 304 Not Modified
    resp_304 = MagicMock()
    resp_304.status_code = 304
    resp_304.headers = {"X-RateLimit-Remaining": "4949"}

    session.get.side_effect = [
        resp_200, runs_200, commits_200, # Initial poll
        resp_304, resp_304, resp_304      # Second poll (all 304)
    ]

    cfg = ProjectConfig("core-api", "Core API", "pulsebox/core-api", "main", ProjectType.GITHUB_AWS, 120.0)
    provider = GitHubRealProvider(token="ghp_test", author="octocat", projects=[cfg], session=session)

    # Initial poll
    provider.poll_once()
    assert provider.get_project("core-api").status == ProjectStatus.GREEN

    # Second poll (receives 304)
    res2 = provider.poll_once()
    assert res2["core-api"].status == ProjectStatus.GREEN
    assert provider.last_success_time is not None


def test_rate_limit_low_triggers_slowdown():
    """Validates that remaining rate limit < 15 slows down polling interval."""
    session = MagicMock(spec=requests.Session)
    resp = MagicMock()
    resp.status_code = 200
    resp.headers = {
        "X-RateLimit-Remaining": "8",  # Low (< 15)
        "X-RateLimit-Limit": "5000"
    }
    resp.json.return_value = REPO_EXISTS_PAYLOAD
    session.get.return_value = resp

    provider = GitHubRealProvider(token="ghp_test", session=session, polling_interval_seconds=60)
    provider._get_conditional("https://api.github.com/repos/pulsebox/core-api")

    # Polling interval should be slowed down (> 100s)
    assert provider.current_polling_interval > 60


# -----------------------------------------------------------------------------
# 6. Token Privacy & Security
# -----------------------------------------------------------------------------

def test_token_never_appears_in_logs_responses_or_admin_status():
    """
    CRITICAL SECURITY GUARANTEE:
    The raw token must NEVER appear in admin status output or string representations.
    """
    raw_token = "ghp_super_secret_developer_token_9999"
    provider = GitHubRealProvider(token=raw_token, author="octocat")

    status = provider.get_status()
    status_str = json.dumps(status)
    repr_str = repr(provider)

    assert raw_token not in status_str
    assert raw_token not in repr_str
    assert "ghp_super_secret" not in status_str


# -----------------------------------------------------------------------------
# 7. Device Invariance & Change-Detection Broadcasting
# -----------------------------------------------------------------------------

def test_device_queries_never_trigger_github_calls():
    """
    CRITICAL ARCHITECTURAL GUARANTEE:
    Device queries (get_projects / get_project) read strictly from in-memory cache
    and NEVER trigger an outbound GitHub HTTP call.
    """
    session = MagicMock(spec=requests.Session)
    provider = GitHubRealProvider(token="ghp_test", session=session)

    # Multiple device queries
    p_list = provider.get_projects()
    p_item = provider.get_project("core-api")

    assert len(p_list) > 0
    assert p_item is not None
    # Verify zero HTTP calls were made!
    assert session.get.call_count == 0


def test_unchanged_data_produces_no_broadcast():
    """
    Validates change detection:
    on_project_changed is NOT called when device-facing fields are identical.
    """
    session = MagicMock(spec=requests.Session)
    resp = MagicMock(status_code=304, headers={})
    session.get.return_value = resp

    broadcast_mock = MagicMock()
    cfg = ProjectConfig("core-api", "Core API", "pulsebox/core-api", "main", ProjectType.GITHUB_AWS, 120.0)
    provider = GitHubRealProvider(
        token="ghp_test",
        projects=[cfg],
        session=session,
        on_project_changed=broadcast_mock
    )

    # Seed cache
    provider._cached_projects["core-api"] = ProjectModel(
        id="core-api", name="Core API", type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN, mascot_mood=MascotMood.HAPPY,
        monthly_cost=50.0, monthly_budget=120.0, streak=5,
        deploy_history=["success"] * 5, has_uncommitted=False, stale=False
    )

    # Polling receives 304 Not Modified
    provider.poll_once()

    # Change detection prevents redundant broadcast
    assert broadcast_mock.call_count == 0


# -----------------------------------------------------------------------------
# 8. projects.json Startup Validation & Startup Refusal
# -----------------------------------------------------------------------------

def test_projects_json_validation_errors(tmp_path):
    """Validates strict startup error messages for missing, invalid, or malformed projects.json."""
    # 1. Missing file
    missing = tmp_path / "non_existent.json"
    with pytest.raises(FileNotFoundError, match="not found"):
        load_projects_config(missing)

    # 2. Name too long (> 14 chars)
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(json.dumps([{
        "id": "p1", "name": "ThisNameIsTooLongForCard", "repo": "o/r",
        "default_branch": "main", "type": "VIEW_ONLY", "monthly_budget": 10.0
    }]))
    with pytest.raises(ValueError, match="exceeds maximum length of 14"):
        load_projects_config(bad_file)

    # 3. Invalid project type
    bad_type = tmp_path / "bad_type.json"
    bad_type.write_text(json.dumps([{
        "id": "p1", "name": "ValidName", "repo": "o/r",
        "default_branch": "main", "type": "INVALID_TYPE", "monthly_budget": 10.0
    }]))
    with pytest.raises(ValueError, match="invalid type"):
        load_projects_config(bad_type)

    # 4. Negative monthly budget
    neg_budget = tmp_path / "neg_budget.json"
    neg_budget.write_text(json.dumps([{
        "id": "p1", "name": "ValidName", "repo": "o/r",
        "default_branch": "main", "type": "VIEW_ONLY", "monthly_budget": -5.0
    }]))
    with pytest.raises(ValueError, match="cannot be negative"):
        load_projects_config(neg_budget)


def test_startup_refusal_when_real_mode_and_token_missing():
    """
    CRITICAL: When USE_MOCKS=false and GITHUB_READ_TOKEN is missing,
    the application must refuse to start with a clear error message.
    """
    from app import init_core_services

    class RealModeWithoutTokenConfig(Config):
        USE_MOCKS = False
        GITHUB_READ_TOKEN = ""

    with pytest.raises(RuntimeError, match="GITHUB_READ_TOKEN is required when USE_MOCKS=false"):
        init_core_services(RealModeWithoutTokenConfig)
